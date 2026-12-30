from django.test import TestCase
from django.urls import reverse

from .models import Classroom, GradeReport, SubjectGrade, Timetable, User
from .views import build_report_docx, normalize_session


class SessionTermFixTests(TestCase):
    def setUp(self):
        self.room = Classroom.objects.create(name='J.S.S 1')
        self.student = User.objects.create_user(
            username='student1', password='pw', role='student',
            first_name='Ada', last_name='Test', classroom=self.room)
        self.teacher = User.objects.create_user(
            username='teacher1', password='pw', role='teacher')
        self.admin = User.objects.create_user(
            username='admin1', password='pw', role='admin')
        self.old_report = GradeReport.objects.create(
            student=self.student, classroom=self.room,
            session='2025/2026', term='3rd Term')
        SubjectGrade.objects.create(
            student=self.student, report=self.old_report, subject='Maths',
            first_test=10, second_test=10, exam=30, grade_comment='Old')
        self.new_report = GradeReport.objects.create(
            student=self.student, classroom=self.room,
            session='2026/2027', term='1st Term')
        SubjectGrade.objects.create(
            student=self.student, report=self.new_report, subject='English',
            first_test=15, second_test=15, exam=40, grade_comment='New')

    def test_normalize_session(self):
        self.assertEqual(normalize_session('2026/27'), '2026/2027')
        self.assertEqual(normalize_session('2026 / 2027'), '2026/2027')
        self.assertEqual(normalize_session('2026/2027'), '2026/2027')

    def test_student_grades_filtered_by_session_term(self):
        self.client.force_login(self.student)
        resp = self.client.get(reverse('student_test_examination_grades'),
                               {'session': '2026/27', 'term': '1st Term'})
        self.assertEqual(resp.status_code, 200)
        subjects = [g.subject for g in resp.context['grades']]
        self.assertEqual(subjects, ['English'])

    def test_admin_docx_download_only_selected_report(self):
        self.client.force_login(self.admin)
        resp = self.client.get(
            reverse('admin_download_grade_report_pdf', args=[self.student.id]),
            {'format': 'docx', 'session': '2026/2027', 'term': '1st Term'})
        self.assertEqual(resp.status_code, 200)
        self.assertIn('wordprocessingml', resp['Content-Type'])
        self.assertTrue(resp.content[:2] == b'PK')
        from docx import Document
        import io
        doc = Document(io.BytesIO(resp.content))
        text = '\n'.join(p.text for p in doc.paragraphs)
        table_text = '\n'.join(c.text for t in doc.tables for r in t.rows for c in r.cells)
        self.assertIn('1ST TERM ASSESSMENT', text)
        self.assertIn('English', table_text)
        self.assertNotIn('Maths', table_text)

    def test_admin_pdf_download_still_works(self):
        self.client.force_login(self.admin)
        resp = self.client.get(
            reverse('admin_download_grade_report_pdf', args=[self.student.id]),
            {'format': 'pdf', 'session': '2026/2027', 'term': '1st Term'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        self.assertTrue(resp.content[:4] == b'%PDF')

    def test_docx_builder_direct(self):
        buf = build_report_docx(self.student, self.new_report,
                                self.new_report.subject_grades.all(), [])
        self.assertTrue(buf.getvalue()[:2] == b'PK')

    def test_rollover_creates_blank_sheets_idempotently(self):
        Timetable.objects.create(
            classroom=self.room, teacher=self.teacher, subject='Science',
            day='Monday', start_time='08:00', end_time='09:00')
        self.client.force_login(self.admin)
        url = reverse('admin_start_new_session')
        data = {'session': '2026/27', 'term': '2nd Term', 'classroom': self.room.name}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        reports = GradeReport.objects.filter(
            student=self.student, session='2026/2027', term='2nd Term')
        self.assertEqual(reports.count(), 1)
        subjects = set(reports.first().subject_grades.values_list('subject', flat=True))
        self.assertTrue({'Maths', 'English', 'Science'} <= subjects)

    def test_student_cannot_edit_or_delete_grades(self):
        grade = self.new_report.subject_grades.first()
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse('edit_grade', args=[grade.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('delete_final_grade', args=[grade.id])).status_code, 403)
        self.assertTrue(SubjectGrade.objects.filter(id=grade.id).exists())

    def test_delete_requires_post(self):
        grade = self.new_report.subject_grades.first()
        self.client.force_login(self.admin)
        self.client.get(reverse('delete_student_grade', args=[grade.id]))
        self.assertTrue(SubjectGrade.objects.filter(id=grade.id).exists())

    def test_add_timetable_requires_admin(self):
        self.assertIn(self.client.get(reverse('add_timetable_period')).status_code, (302, 403))
        self.client.force_login(self.student)
        # user_passes_test redirects non-admins to login rather than 403.
        self.assertIn(self.client.get(reverse('add_timetable_period')).status_code, (302, 403))
