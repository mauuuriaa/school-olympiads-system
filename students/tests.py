import io

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from openpyxl import Workbook

from core.models import UserProfile
from . import importer
from .models import Student


def xlsx(*sheets):
    """sheets: (название, [строки])"""
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets:
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def upload(content, name='list.xlsx'):
    return SimpleUploadedFile(name, content)


class ReadAndMapTests(SimpleTestCase):
    def test_xlsx_read_skips_empty_rows_keeps_row_numbers(self):
        data = xlsx(('Лист1', [['№', 'ФИО', 'Класс'], [], [1, 'Иванов Иван Иванович', '9 А'], [2, 'Петрова Анна', 10.0]]))
        table = importer.read_table(upload(data))
        self.assertEqual(table['headers'], ['№', 'ФИО', 'Класс'])
        self.assertEqual([r['loc'] for r in table['rows']], ['строка 3', 'строка 4'])
        self.assertEqual(table['rows'][1]['cells'], ['2', 'Петрова Анна', '10'])  # 10.0 -> «10»

    def test_csv_cp1251_semicolon(self):
        raw = 'Фамилия;Имя;Класс\nИванов;Иван;9А\n'.encode('cp1251')
        table = importer.read_table(upload(raw, 'a.csv'))
        self.assertEqual(table['headers'], ['Фамилия', 'Имя', 'Класс'])
        self.assertEqual(table['rows'][0]['cells'], ['Иванов', 'Иван', '9А'])

    def test_csv_utf8_bom_comma(self):
        raw = '\ufeffФамилия,Имя,Класс\nИванов,Иван,9 А\n'.encode('utf-8')
        self.assertEqual(importer.read_table(upload(raw, 'a.csv'))['rows'][0]['cells'], ['Иванов', 'Иван', '9 А'])

    def test_rejects_wrong_formats(self):
        for name, part in [('a.xlsm', 'макрос'), ('a.xls', '.xls'), ('a.pdf', 'только')]:
            with self.assertRaises(importer.ImportFileError) as ctx:
                importer.read_table(upload(b'x', name))
            self.assertIn(part, str(ctx.exception).lower() if part.islower() else str(ctx.exception))

    def test_broken_xlsx_and_empty_file(self):
        with self.assertRaises(importer.ImportFileError):
            importer.read_table(upload(b'not a zip'))
        with self.assertRaises(importer.ImportFileError):
            importer.read_table(upload(xlsx(('A', [['ФИО', 'Класс']]))))  # только шапка

    def test_several_sheets_with_same_header_are_merged(self):
        data = xlsx(('5 класс', [['ФИО', 'Класс'], ['Иванов Иван', '5 А']]), ('6 класс', [['ФИО', 'Класс'], ['Петров Пётр', '6 Б']]))
        table = importer.read_table(upload(data))
        self.assertEqual([r['loc'] for r in table['rows']], ['лист «5 класс», строка 2', 'лист «6 класс», строка 2'])

    def test_sheets_with_different_headers_are_rejected(self):
        data = xlsx(('A', [['ФИО', 'Класс'], ['Иванов Иван', '5 А']]), ('B', [['Фамилия', 'Имя', 'Класс'], ['Петров', 'Пётр', '6 Б']]))
        with self.assertRaises(importer.ImportFileError):
            importer.read_table(upload(data))

    def test_suggestions(self):
        headers = ['№ п/п', 'Ф.И.О.', 'Класс', 'Дата рождения']
        self.assertEqual(importer.suggest_mapping(headers), [importer.SKIP, 'fio', 'class', ''])
        self.assertEqual(importer.suggest_mapping(['Фамилия', 'Имя', 'Отчество', 'Параллель', 'Буква']),
                         ['surname', 'first_name', 'patronymic', 'grade', 'letter'])
        # «Класс» и «Параллель» вместе не предлагаем: нужен что-то один
        self.assertEqual(importer.suggest_mapping(['ФИО', 'Класс', 'Параллель']), ['fio', 'class', ''])
        # один и тот же столбец дважды: второй остаётся нераспознанным
        self.assertEqual(importer.suggest_mapping(['Класс', 'Класс обучения']), ['class', ''])

    def test_mapping_errors(self):
        h = ['A', 'B', 'C']
        self.assertEqual(importer.mapping_errors(h, ['fio', 'class', importer.SKIP]), [])
        self.assertTrue(any('Нужен класс' in e for e in importer.mapping_errors(h, ['surname', 'first_name', 'grade'])))  # нет буквы
        self.assertTrue(any('Укажите' in e for e in importer.mapping_errors(h, ['fio', 'class', ''])))
        self.assertTrue(any('несколь' in e for e in importer.mapping_errors(h, ['fio', 'fio', 'class'])))
        self.assertTrue(importer.mapping_errors(h, ['fio', 'surname', 'class']))


class ParseTests(SimpleTestCase):
    def parse(self, headers, rows, mapping):
        table = {'headers': headers, 'examples': [''] * len(headers),
                 'rows': [{'loc': f'строка {i + 2}', 'cells': r} for i, r in enumerate(rows)]}
        return importer.parse_rows(table, mapping)

    def test_good_rows_are_normalised(self):
        recs, errors = self.parse(['ФИО', 'Класс'], [['иванов иван иванович', '9а'], ['Петрова-Сидорова Анна', '10 Б']], ['fio', 'class'])
        self.assertEqual(errors, [])
        self.assertEqual((recs[0]['surname'], recs[0]['school_class']), ('Иванов', '9 А'))
        self.assertEqual((recs[1]['surname'], recs[1]['patronymic']), ('Петрова-Сидорова', ''))

    def test_grade_and_letter_columns(self):
        recs, errors = self.parse(['Ф', 'И', 'Параллель', 'Буква'], [['Иванов', 'Иван', '9', 'А']], ['surname', 'first_name', 'grade', 'letter'])
        self.assertEqual((errors, recs[0]['school_class']), ([], '9 А'))

    def test_errors_have_row_and_reason(self):
        _, errors = self.parse(['ФИО', 'Класс'], [['Иванов', '9 А'], ['Иван1 Иванов', '12 А'], ['Сидоров Сидор', '']], ['fio', 'class'])
        by_row = {}
        for e in errors:
            by_row.setdefault(e['loc'], []).append(e['text'])
        self.assertIn('два или три слова', by_row['строка 2'][0])
        self.assertTrue(any('не распознан' in t for t in by_row['строка 3']))
        self.assertTrue(any('Не указан класс' in t for t in by_row['строка 4']))

    def test_duplicate_inside_file(self):
        recs, errors = self.parse(['ФИО', 'Класс'], [['Иванов Иван', '9 А'], ['иванов иван', '9а']], ['fio', 'class'])
        self.assertEqual(len(recs), 1)
        self.assertIn('строка 2', errors[0]['text'])


class PlanTests(TestCase):
    def student(self, surname, name, klass, patronymic='', status=Student.STUDIES):
        return Student.objects.create(surname=surname, first_name=name, patronymic=patronymic, school_class=klass, status=status)

    def run_plan(self, rows, mode=importer.MODE_ADD):
        table = {'headers': ['ФИО', 'Класс'], 'examples': ['', ''],
                 'rows': [{'loc': f'строка {i + 2}', 'cells': r} for i, r in enumerate(rows)]}
        return importer.run_import(table, ['fio', 'class'], mode)

    def test_new_changed_unchanged(self):
        self.student('Иванов', 'Иван', '8 А')
        self.student('Петров', 'Пётр', '9 Б')
        plan = self.run_plan([['Иванов Иван', '9 А'], ['Петров Пётр', '9 Б'], ['Новиков Николай', '5 В']])
        self.assertEqual((len(plan.new), len(plan.updates), plan.unchanged, plan.errors), (1, 1, 1, []))
        self.assertEqual(plan.updates[0][1:], ('8 А', '9 А'))

    def test_yo_and_case_insensitive_match(self):
        self.student('Фёдоров', 'Пётр', '8 А')
        plan = self.run_plan([['фёдоров ПЕТР', '9 А']])
        self.assertEqual((len(plan.new), len(plan.updates)), (0, 1))

    def test_add_mode_does_not_touch_others(self):
        self.student('Иванов', 'Иван', '11 А')
        plan = self.run_plan([['Новиков Николай', '5 В']], importer.MODE_ADD)
        self.assertEqual((plan.graduates, plan.left), ([], []))

    def test_sync_mode_graduates_and_left(self):
        self.student('Выпускников', 'Иван', '11 А')
        self.student('Выбывшев', 'Пётр', '8 Б')
        self.student('Остался', 'Олег', '7 А')
        self.student('Давно', 'Выпускник', '11 А', status=Student.GRADUATE)   # уже не «учится»: не трогаем
        plan = self.run_plan([['Остался Олег', '8 А']], importer.MODE_SYNC)
        self.assertEqual([s.surname for s in plan.graduates], ['Выпускников'])
        self.assertEqual([s.surname for s in plan.left], ['Выбывшев'])

    def test_namesakes_choose_by_class_or_one_below(self):
        a = self.student('Иванов', 'Иван', '8 А')
        self.student('Иванов', 'Иван', '5 Б')
        plan = self.run_plan([['Иванов Иван', '9 А']])           # 8 А -> 9 А: параллель ниже
        self.assertEqual(plan.errors, [])
        self.assertEqual(plan.updates[0][0].pk, a.pk)

    def test_namesakes_not_resolved_is_error(self):
        self.student('Иванов', 'Иван', '5 А')
        self.student('Иванов', 'Иван', '5 Б')
        plan = self.run_plan([['Иванов Иван', '9 А']])
        self.assertEqual(len(plan.errors), 1)
        self.assertIn('несколько', plan.errors[0]['text'])

    def test_two_rows_cannot_match_same_student(self):
        self.student('Иванов', 'Иван', '8 А')
        plan = self.run_plan([['Иванов Иван', '9 А'], ['Иванов Иван', '9 Б']])
        self.assertEqual(len(plan.errors), 1)

    def test_apply_is_all_or_nothing_and_changes_everything(self):
        stay = self.student('Иванов', 'Иван', '8 А')
        grad = self.student('Выпускников', 'Иван', '11 А')
        gone = self.student('Выбывшев', 'Пётр', '8 Б')
        plan = self.run_plan([['Иванов Иван', '9 А'], ['Новиков Николай', '5 В']], importer.MODE_SYNC)
        importer.apply_plan(plan)
        for obj in (stay, grad, gone):
            obj.refresh_from_db()
        self.assertEqual(stay.school_class, '9 А')
        self.assertEqual((grad.status, gone.status), (Student.GRADUATE, Student.LEFT))
        new = Student.objects.get(surname='Новиков')
        self.assertEqual((new.status, new.school_class), (Student.STUDIES, '5 В'))

    def test_plan_with_errors_cannot_be_applied(self):
        plan = self.run_plan([['Иванов', '9 А']])
        with self.assertRaises(ValueError):
            importer.apply_plan(plan)


class RuPluralTests(SimpleTestCase):
    def test_forms(self):
        from .templatetags.students_tags import ru_plural
        f = 'ученик,ученика,учеников'
        self.assertEqual([ru_plural(n, f) for n in (1, 2, 5, 11, 12, 21, 24, 100, 111)],
                         ['ученик', 'ученика', 'учеников', 'учеников', 'учеников', 'ученик', 'ученика', 'учеников', 'учеников'])


class ImportViewsTests(TestCase):
    def setUp(self):
        user = User.objects.create_user('deputy', password='x')
        UserProfile.objects.create(user=user, role=UserProfile.DEPUTY)
        self.client.login(username='deputy', password='x')

    def start(self, content, mode='add', name='list.xlsx'):
        return self.client.post(reverse('student_import'), {'file': SimpleUploadedFile(name, content), 'mode': mode}, follow=True)

    def good_file(self):
        return xlsx(('Лист1', [['№', 'ФИО', 'Класс'], [1, 'Иванов Иван Иванович', '9 А'], [2, 'Петрова Анна', '10 Б']]))

    def test_full_flow_creates_students(self):
        r = self.start(self.good_file())
        self.assertRedirects(r, reverse('student_import_mapping'))
        columns = r.context['columns']
        self.assertEqual([c['selected'] for c in columns], [importer.SKIP, 'fio', 'class'])      # подсказка по шапке
        r = self.client.post(reverse('student_import_mapping'), {'map_0': 'skip', 'map_1': 'fio', 'map_2': 'class'}, follow=True)
        self.assertRedirects(r, reverse('student_import_preview'))
        self.assertEqual(len(r.context['plan'].new), 2)
        self.assertEqual(Student.objects.count(), 0)                                             # проверка ничего не меняет
        r = self.client.post(reverse('student_import_apply'), follow=True)
        self.assertRedirects(r, reverse('student_import_done'))
        self.assertEqual(Student.objects.count(), 2)
        self.assertContains(r, 'Загрузка завершена')
        self.assertEqual(r.context['result']['new'], 2)
        r = self.client.get(reverse('student_import_done'))                                      # экран показывается один раз
        self.assertRedirects(r, reverse('student_list'))

    def test_unmapped_column_blocks_continue(self):
        self.start(xlsx(('A', [['Дата', 'ФИО', 'Класс'], ['2010', 'Иванов Иван', '9 А']])))
        r = self.client.post(reverse('student_import_mapping'), {'map_0': '', 'map_1': 'fio', 'map_2': 'class'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Укажите, что содержится в столбце')
        self.assertContains(r, 'Сопоставьте колонки')

    def test_errors_cancel_whole_import(self):
        data = xlsx(('A', [['ФИО', 'Класс'], ['Иванов Иван', '9 А'], ['Петров Пётр', '15 Я']]))
        self.start(data)
        r = self.client.post(reverse('student_import_mapping'), {'map_0': 'fio', 'map_1': 'class'}, follow=True)
        self.assertContains(r, 'строка 3')
        self.assertContains(r, 'не распознан')
        self.assertNotContains(r, 'Применить загрузку')
        self.client.post(reverse('student_import_apply'), follow=True)
        self.assertEqual(Student.objects.count(), 0)                                             # ни одной записи

    def test_bad_file_shows_error_on_upload_page(self):
        r = self.start(b'junk', name='list.xlsm')
        self.assertContains(r, 'макрос')

    def test_head_of_department_cannot_import(self):
        user = User.objects.create_user('head', password='x')
        UserProfile.objects.create(user=user, role=UserProfile.HEAD)
        self.client.login(username='head', password='x')
        self.assertRedirects(self.client.get(reverse('student_import')), reverse('home'))

    def test_apply_without_start_redirects(self):
        r = self.client.post(reverse('student_import_apply'), follow=True)
        self.assertRedirects(r, reverse('student_import'))

    def test_cancel_clears_session(self):
        self.start(self.good_file())
        self.client.post(reverse('student_import_cancel'))
        r = self.client.get(reverse('student_import_mapping'), follow=True)
        self.assertRedirects(r, reverse('student_import'))
