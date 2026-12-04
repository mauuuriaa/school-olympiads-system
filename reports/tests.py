from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from core.models import Department, Subject, UserProfile
from results.models import Mentor, Olympiad, Result
from students.models import Student


class ReportOrderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        dep = Department.objects.create(name='Точные науки')
        cls.math = Subject.objects.create(name='Математика', department=dep)
        cls.info = Subject.objects.create(name='Информатика', department=dep)
        cls.olymp = Olympiad.objects.create(name='ВсОШ')
        cls.mentor = Mentor.objects.create(surname='Орлова', first_name='Н')
        user = User.objects.create_user('deputy', password='x')
        UserProfile.objects.create(user=user, role=UserProfile.DEPUTY)
        # (фамилия, класс, предмет, балл, статус, этап)
        data = [
            ('Яблоков', '5 А', cls.math, 40, 'Участник', 'школьный'),
            ('Абрамов', '10 А', cls.math, 90, 'Победитель', 'региональный'),
            ('Борисов', '5 Б', cls.info, 70, 'Призёр', 'муниципальный'),
            ('Абрамов', '10 А', cls.info, 55, 'Участник', 'школьный'),
            ('Власов', '9 А', None, None, 'Участник', ''),
        ]
        for surname, klass, subject, score, status, stage in data:
            student, _ = Student.objects.get_or_create(surname=surname, first_name='Иван', school_class=klass)
            Result.objects.create(student=student, olympiad=cls.olymp, subject=subject, stage=stage, academic_year='2026/2027',
                                  student_class=klass, olympiad_class=klass.split()[0], status=status,
                                  score=Decimal(score) if score is not None else None,
                                  mentor=cls.mentor if subject == cls.math else None)

    def setUp(self):
        self.client.login(username='deputy', password='x')

    def rows(self, **params):
        params = {'run': '1', 'columns': ['student', 'subject', 'student_class', 'score'], **params}
        response = self.client.get(reverse('report_builder'), params)
        self.assertEqual(response.status_code, 200)
        return response.context['rows']

    def cells(self, **params):
        return [r['cells'] for r in self.rows(**params) if 'cells' in r]

    def test_default_is_alphabetical_by_fio(self):
        names = [c[0] for c in self.cells()]
        self.assertEqual(names, sorted(names))

    def test_group_by_subject_keeps_subjects_together(self):
        rows = self.rows(group='subject', headers='1')
        headers = [r['header'] for r in rows if 'header' in r]
        # Информатика, Математика, затем «Без предмета»; каждая группа встречается один раз
        self.assertEqual(headers, ['Предмет: Информатика', 'Предмет: Математика', 'Предмет: Без предмета'])
        # внутри группы — по ФИО
        info = [r['cells'] for r in rows[1:3]]
        self.assertEqual([c[0] for c in info], ['Абрамов Иван', 'Борисов Иван'])

    def test_group_by_subject_then_class_is_natural(self):
        cells = self.cells(group='subject', sort='student_class')
        math = [c for c in cells if c[1] == 'Математика']
        self.assertEqual([c[2] for c in math], ['5 А', '10 А'])  # 5 раньше 10

    def test_score_desc_nulls_last_even_reversed(self):
        scores = [c[3] for c in self.cells(sort='score')]
        self.assertEqual(scores, ['90', '70', '55', '40', '—'])
        scores = [c[3] for c in self.cells(sort='score', reverse='1')]
        self.assertEqual(scores, ['40', '55', '70', '90', '—'])

    def test_status_order_and_stage_order(self):
        statuses = [c[0] for c in self.cells(sort='status')]
        self.assertEqual(statuses[0], 'Абрамов Иван')  # победитель
        rows = self.rows(group='stage', headers='1', columns=['student'])
        headers = [r['header'] for r in rows if 'header' in r]
        self.assertEqual(headers, ['Этап: школьный', 'Этап: муниципальный', 'Этап: региональный', 'Этап: Этап не указан'])

    def test_no_headers_when_not_asked_or_no_group(self):
        self.assertFalse([r for r in self.rows(group='subject') if 'header' in r])
        self.assertFalse([r for r in self.rows(headers='1') if 'header' in r])

    def test_invalid_values_fall_back_to_defaults(self):
        self.assertEqual(len(self.cells(group='bogus', sort='bogus')), 5)

    def test_excel_has_group_headers_and_all_rows(self):
        response = self.client.get(reverse('report_excel'), {'columns': ['student', 'score'], 'group': 'subject', 'headers': '1', 'sort': 'score'})
        ws = load_workbook(BytesIO(response.content)).active
        values = [[c for c in row] for row in ws.iter_rows(values_only=True)]
        self.assertEqual(values[0], ['Ученик', 'Балл'])
        self.assertEqual(values[1][0], 'Предмет: Информатика')
        self.assertEqual(values[2], ['Борисов Иван', 70.0])  # внутри группы по баллу, от большего
        group_rows = [v for v in values if str(v[0]).startswith('Предмет: ')]
        self.assertEqual(len(group_rows), 3)
        self.assertEqual(len(values) - 1 - len(group_rows), 5)  # все 5 результатов выгружены

    def test_excel_without_columns_redirects(self):
        response = self.client.get(reverse('report_excel'))
        self.assertRedirects(response, reverse('report_builder'))
