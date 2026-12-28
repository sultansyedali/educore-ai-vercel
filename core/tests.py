from django.test import TestCase
from django.contrib.auth.models import User
from django.utils import timezone
from decimal import Decimal
from rest_framework.test import APIClient
from . import models as m
class Base(TestCase):
    def setUp(self):
        self.plan=m.Plan.objects.create(name="TestPlan",max_students=2,max_staff=10)
        self.t1=m.Tenant.objects.create(name="School One",slug="one",plan=self.plan,subscription_status="active")
        self.t2=m.Tenant.objects.create(name="School Two",slug="two",plan=self.plan,subscription_status="active")
        self.owner=User.objects.create_user("owner1",password="Strong@12345"); m.Membership.objects.create(user=self.owner,tenant=self.t1,role="admin")
        self.owner2=User.objects.create_user("owner2",password="Strong@12345"); m.Membership.objects.create(user=self.owner2,tenant=self.t2,role="admin")
        self.student_user=User.objects.create_user("stud1",password="Strong@12345"); m.Membership.objects.create(user=self.student_user,tenant=self.t1,role="student")
        self.g1=m.GradeLevel.objects.create(tenant=self.t1,name="Grade 9"); self.g2=m.GradeLevel.objects.create(tenant=self.t2,name="Grade 9")
        self.s1=m.Student.objects.create(tenant=self.t1,admission_no="A-001",full_name="One Student",grade=self.g1)
        self.s2=m.Student.objects.create(tenant=self.t2,admission_no="B-001",full_name="Two Student",grade=self.g2)
        self.c=APIClient()
    def test_cross_tenant_isolation_list_and_detail(self):
        self.c.force_authenticate(self.owner)
        r=self.c.get("/api/v1/students/"); names=[x["full_name"] for x in r.data["results"]]
        assert "One Student" in names and "Two Student" not in names
        r2=self.c.get(f"/api/v1/students/{self.s2.pk}/"); assert r2.status_code==404, r2.status_code
    def test_rbac_student_cannot_create_student(self):
        self.c.force_authenticate(self.student_user)
        r=self.c.post("/api/v1/students/",{"admission_no":"X-1","full_name":"Hacker"},format="json"); assert r.status_code==403, r.status_code
    def test_admission_conversion_no_duplicate(self):
        app=m.AdmissionApplication.objects.create(tenant=self.t1,applicant_name="New Kid",grade=self.g1,source="online")
        self.c.force_authenticate(self.owner)
        r=self.c.post(f"/api/v1/admissions/{app.pk}/convert/",{"admission_no":"ADM-100"},format="json"); assert r.status_code==200, r.data
        r2=self.c.post(f"/api/v1/admissions/{app.pk}/convert/",{"admission_no":"ADM-100"},format="json")
        assert m.Student.objects.filter(tenant=self.t1,admission_no="ADM-100").count()==1
    def test_fee_invoice_payment_balance(self):
        inv=m.Invoice.objects.create(tenant=self.t1,student=self.s1,issue_date=timezone.localdate(),due_date=timezone.localdate())
        m.InvoiceLine.objects.create(tenant=self.t1,invoice=inv,description="Tuition",amount=Decimal("17000"))
        assert inv.total==Decimal("17000") and inv.balance==Decimal("17000")
        pay=m.Payment.objects.create(tenant=self.t1,invoice=inv,amount=Decimal("10000"),method="cash")
        inv.refresh_from_db(); assert inv.balance==Decimal("7000") and inv.status=="partial"
        assert hasattr(pay,"receipt") and pay.receipt.receipt_no.startswith("REC-")
        m.Payment.objects.create(tenant=self.t1,invoice=inv,amount=Decimal("7000"),method="bank")
        assert inv.balance==Decimal("0") and inv.status=="paid"
    def test_attendance_create_and_correction_requires_reason(self):
        sec=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="A")
        sess=m.AttendanceSession.objects.create(tenant=self.t1,grade=self.g1,section=sec,date=timezone.localdate())
        rec=m.AttendanceRecord.objects.create(tenant=self.t1,session=sess,student=self.s1,status="absent")
        self.c.force_authenticate(self.owner)
        r=self.c.patch(f"/api/v1/attendance-records/{rec.pk}/",{"status":"present"},format="json"); assert r.status_code==400, r.data
        r2=self.c.patch(f"/api/v1/attendance-records/{rec.pk}/",{"status":"present","correction_reason":"Student arrived, register corrected"},format="json"); assert r2.status_code==200, r2.data
    def test_plan_limit_enforced(self):
        # plan max_students=2, t1 already has 1 active; second ok, third must fail at model level
        m.Student.objects.create(tenant=self.t1,admission_no="A-002",full_name="Second",grade=self.g1)
        with self.assertRaises(Exception):
            m.Student.objects.create(tenant=self.t1,admission_no="A-003",full_name="Third",grade=self.g1)
    def test_stats_and_dashboard(self):
        self.c.force_authenticate(self.owner)
        r=self.c.get("/api/v1/stats/"); assert r.status_code==200 and r.data["students"]>=1
        self.client.force_login(self.owner)  # root sends each role to its own portal (redesign, 13 Dec 2026)
        r2=self.client.get("/",follow=True); assert r2.status_code==200 and b"EduCore AI" in r2.content

class ExamsResultsTests(TestCase):
    def setUp(self):
        self.plan=m.Plan.objects.create(name="EXPlan",max_students=100,max_staff=50)
        self.t1=m.Tenant.objects.create(name="Exam One",slug="ex-one",plan=self.plan,subscription_status="active")
        self.t2=m.Tenant.objects.create(name="Exam Two",slug="ex-two",plan=self.plan,subscription_status="active")
        self.owner=User.objects.create_user("ex_owner",password="Strong@12345"); m.Membership.objects.create(user=self.owner,tenant=self.t1,role="admin")
        self.principal=User.objects.create_user("ex_principal",password="Strong@12345"); m.Membership.objects.create(user=self.principal,tenant=self.t1,role="admin")
        self.teacher_user=User.objects.create_user("ex_teacher",password="Strong@12345"); m.Membership.objects.create(user=self.teacher_user,tenant=self.t1,role="teacher")
        self.student_user=User.objects.create_user("ex_student",password="Strong@12345"); m.Membership.objects.create(user=self.student_user,tenant=self.t1,role="student")
        self.accountant=User.objects.create_user("ex_acc",password="Strong@12345"); m.Membership.objects.create(user=self.accountant,tenant=self.t1,role="accountant")
        self.owner2=User.objects.create_user("ex_owner2",password="Strong@12345"); m.Membership.objects.create(user=self.owner2,tenant=self.t2,role="admin")
        self.g1=m.GradeLevel.objects.create(tenant=self.t1,name="Grade 9"); self.g2=m.GradeLevel.objects.create(tenant=self.t2,name="Grade 9")
        self.sec=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="A")
        self.stu=m.Student.objects.create(tenant=self.t1,admission_no="E-001",full_name="Test Student",grade=self.g1,section=self.sec)
        self.stu2=m.Student.objects.create(tenant=self.t1,admission_no="E-002",full_name="Failing Student",grade=self.g1,section=self.sec)
        self.scale=m.GradeScale.objects.create(tenant=self.t1,name="Standard",is_default=True)
        for grade,lo,hi,gpa in [("A+",90,100,"4.00"),("A",80,90,"3.70"),("B",70,80,"3.00"),("C",60,70,"2.50"),("D",50,60,"2.00"),("F",0,50,"0.00")]:
            m.GradeBand.objects.create(tenant=self.t1,scale=self.scale,grade=grade,min_percent=Decimal(lo),max_percent=Decimal(hi),gpa=Decimal(gpa))
        self.exam=m.Exam.objects.create(tenant=self.t1,name="Mid-Term 2026",exam_type="midterm")
        self.es={}
        for code in ["MATH","ENG","SCI"]:
            sub=m.Subject.objects.create(tenant=self.t1,name=code,code=code)
            self.es[code]=m.ExamSubject.objects.create(tenant=self.t1,exam=self.exam,subject=sub,section=self.sec,max_marks=Decimal("100"),pass_marks=Decimal("40"))
        self.c=APIClient()
    def _mark(self,code,student,val):
        return m.Mark.objects.create(tenant=self.t1,exam_subject=self.es[code],student=student,marks_obtained=Decimal(val))
    def _seed_marks(self):
        for code,val in [("MATH",85),("ENG",78),("SCI",92)]: self._mark(code,self.stu,val)
        for code,val in [("MATH",35),("ENG",55),("SCI",48)]: self._mark(code,self.stu2,val)
    def test_marks_over_max_and_negative_rejected(self):
        self.c.force_authenticate(self.teacher_user)
        r=self.c.post("/api/v1/marks/",{"exam_subject":self.es["MATH"].pk,"student":self.stu.pk,"marks_obtained":"110"},format="json")
        assert r.status_code==400, r.data
        r2=self.c.post("/api/v1/marks/",{"exam_subject":self.es["MATH"].pk,"student":self.stu.pk,"marks_obtained":"-5"},format="json")
        assert r2.status_code==400, r2.data
        assert m.Mark.objects.filter(tenant=self.t1).count()==0
    def test_marks_rbac_student_and_accountant_forbidden(self):
        for u in (self.student_user,self.accountant):
            self.c.force_authenticate(u)
            r=self.c.post("/api/v1/marks/",{"exam_subject":self.es["MATH"].pk,"student":self.stu.pk,"marks_obtained":"50"},format="json")
            assert r.status_code==403, (u.username,r.status_code)
        self.c.force_authenticate(self.teacher_user)
        r3=self.c.post("/api/v1/marks/",{"exam_subject":self.es["MATH"].pk,"student":self.stu.pk,"marks_obtained":"50"},format="json")
        assert r3.status_code==201, r3.data
    def test_result_calculation_correct(self):
        self._seed_marks()
        self.c.force_authenticate(self.owner)
        r=self.c.post(f"/api/v1/exams/{self.exam.pk}/compute-results/")
        assert r.status_code==200 and r.data["results_computed"]==2, r.data
        res=m.StudentResult.objects.get(tenant=self.t1,exam=self.exam,student=self.stu)
        assert res.total_obtained==Decimal("255") and res.total_max==Decimal("300")
        assert res.percentage==Decimal("85.00") and res.overall_grade=="A" and res.gpa==Decimal("3.70"), (res.percentage,res.overall_grade,res.gpa)
        assert res.passed is True and res.rank==1 and res.status=="draft"
        res2=m.StudentResult.objects.get(tenant=self.t1,exam=self.exam,student=self.stu2)
        assert res2.percentage==Decimal("46.00") and res2.overall_grade=="F" and res2.passed is False
        math_detail=[d for d in res2.subjects_detail if d["code"]=="MATH"][0]
        assert math_detail["passed"] is False and math_detail["grade"]=="F"
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="exam.compute_results").exists()
    def test_publication_control_student_visibility(self):
        self._seed_marks()
        self.c.force_authenticate(self.owner); self.c.post(f"/api/v1/exams/{self.exam.pk}/compute-results/")
        res=m.StudentResult.objects.get(tenant=self.t1,exam=self.exam,student=self.stu)
        # Teacher cannot publish
        self.c.force_authenticate(self.teacher_user)
        rp=self.c.post(f"/api/v1/exams/{self.exam.pk}/publish-results/"); assert rp.status_code==403, rp.status_code
        # Student cannot see draft result (list empty, detail 404, report card 404)
        self.c.force_authenticate(self.student_user)
        rl=self.c.get("/api/v1/results/"); assert rl.data["count"]==0, rl.data
        rd=self.c.get(f"/api/v1/results/{res.pk}/"); assert rd.status_code==404, rd.status_code
        rc=self.c.get(f"/api/v1/results/report-card/?student={self.stu.pk}&exam={self.exam.pk}"); assert rc.status_code==404, rc.status_code
        # Publish without approve -> 400
        self.c.force_authenticate(self.principal)
        r0=self.c.post(f"/api/v1/exams/{self.exam.pk}/publish-results/"); assert r0.status_code==400, r0.data
        ra=self.c.post(f"/api/v1/exams/{self.exam.pk}/approve-results/"); assert ra.status_code==200 and ra.data["results_approved"]==2, ra.data
        rp2=self.c.post(f"/api/v1/exams/{self.exam.pk}/publish-results/"); assert rp2.status_code==200 and rp2.data["results_published"]==2, rp2.data
        # Student can now see it
        self.c.force_authenticate(self.student_user)
        rd2=self.c.get(f"/api/v1/results/{res.pk}/"); assert rd2.status_code==200, rd2.status_code
        rc2=self.c.get(f"/api/v1/results/report-card/?student={self.stu.pk}&exam={self.exam.pk}"); assert rc2.status_code==200, rc2.data
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="exam.publish_results").exists()
    def test_report_card_endpoint_totals(self):
        self._seed_marks()
        self.exam.compute_results()
        self.c.force_authenticate(self.owner)
        r=self.c.get(f"/api/v1/results/report-card/?student={self.stu.pk}&exam={self.exam.pk}")
        assert r.status_code==200, r.data
        assert r.data["total_obtained"]=="255" or Decimal(r.data["total_obtained"])==Decimal("255")
        assert Decimal(r.data["total_max"])==Decimal("300") and Decimal(r.data["percentage"])==Decimal("85.00")
        assert r.data["overall_grade"]=="A" and Decimal(r.data["gpa"])==Decimal("3.70") and r.data["passed"] is True and r.data["rank"]==1
        assert len(r.data["subjects"])==3
        sci=[d for d in r.data["subjects"] if d["code"]=="SCI"][0]
        assert Decimal(sci["marks_obtained"])==Decimal("92") and sci["grade"]=="A+"
    def test_cross_tenant_isolation_exams_marks_results(self):
        self._seed_marks(); self.exam.compute_results()
        # tenant2 own exam + result
        scale2=m.GradeScale.objects.create(tenant=self.t2,name="Standard",is_default=True)
        exam2=m.Exam.objects.create(tenant=self.t2,name="Karachi Exam")
        stu2=m.Student.objects.create(tenant=self.t2,admission_no="K-001",full_name="Karachi Student",grade=self.g2)
        res2=m.StudentResult.objects.create(tenant=self.t2,exam=exam2,student=stu2,total_obtained=Decimal("10"),total_max=Decimal("100"),percentage=Decimal("10.00"),status="published")
        mark2_count=m.Mark.objects.filter(tenant=self.t2).count()
        self.c.force_authenticate(self.owner)
        r=self.c.get("/api/v1/exams/"); names=[x["name"] for x in r.data["results"]]; assert "Mid-Term 2026" in names and "Karachi Exam" not in names
        r2=self.c.get(f"/api/v1/exams/{exam2.pk}/"); assert r2.status_code==404
        r3=self.c.get("/api/v1/results/"); ids=[x["id"] for x in r3.data["results"]]; assert res2.pk not in ids
        r4=self.c.get(f"/api/v1/results/{res2.pk}/"); assert r4.status_code==404
        r5=self.c.get(f"/api/v1/results/report-card/?student={stu2.pk}&exam={exam2.pk}"); assert r5.status_code==404
        assert mark2_count==0

class LmsTests(TestCase):
    def setUp(self):
        self.plan=m.Plan.objects.create(name="LMSPlan",max_students=100,max_staff=50)
        self.t1=m.Tenant.objects.create(name="LMS One",slug="lms-one",plan=self.plan,subscription_status="active")
        self.t2=m.Tenant.objects.create(name="LMS Two",slug="lms-two",plan=self.plan,subscription_status="active")
        self.owner=User.objects.create_user("lms_owner",password="Strong@12345"); m.Membership.objects.create(user=self.owner,tenant=self.t1,role="admin")
        self.owner2=User.objects.create_user("lms_owner2",password="Strong@12345"); m.Membership.objects.create(user=self.owner2,tenant=self.t2,role="admin")
        self.teacher_user=User.objects.create_user("lms_teacher",password="Strong@12345"); m.Membership.objects.create(user=self.teacher_user,tenant=self.t1,role="teacher")
        self.student_user=User.objects.create_user("lms_student",password="Strong@12345"); m.Membership.objects.create(user=self.student_user,tenant=self.t1,role="student")
        self.student2_user=User.objects.create_user("lms_student2",password="Strong@12345"); m.Membership.objects.create(user=self.student2_user,tenant=self.t1,role="student")
        self.g1=m.GradeLevel.objects.create(tenant=self.t1,name="Grade 9"); self.g2=m.GradeLevel.objects.create(tenant=self.t2,name="Grade 9")
        self.secA=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="A"); self.secB=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="B")
        self.stu=m.Student.objects.create(tenant=self.t1,admission_no="L-001",full_name="LMS Student",grade=self.g1,section=self.secA,user=self.student_user)
        self.stu_other=m.Student.objects.create(tenant=self.t1,admission_no="L-002",full_name="Classmate",grade=self.g1,section=self.secA)
        self.stu_b=m.Student.objects.create(tenant=self.t1,admission_no="L-003",full_name="Section B Student",grade=self.g1,section=self.secB,user=self.student2_user)
        self.teacher=m.Staff.objects.create(tenant=self.t1,full_name="Ayesha Khan",role_type="teacher",user=self.teacher_user)
        self.subj=m.Subject.objects.create(tenant=self.t1,name="Science",code="SCI")
        self.course=m.CourseSpace.objects.create(tenant=self.t1,subject=self.subj,section=self.secA,teacher=self.teacher,title="Science — Grade 9 A",is_published=True)
        self.course_b=m.CourseSpace.objects.create(tenant=self.t1,subject=self.subj,section=self.secB,teacher=self.teacher,title="Science — Grade 9 B",is_published=True)
        self.module=m.LearningModule.objects.create(tenant=self.t1,course_space=self.course,title="Plants & Photosynthesis",order=1)
        m.Lesson.objects.create(tenant=self.t1,module=self.module,title="Intro to Photosynthesis",content="Notes",order=1,resource_type="video",resource_url="https://example.org/v/1")
        m.Lesson.objects.create(tenant=self.t1,module=self.module,title="Leaf Structure",content="Notes",order=2)
        now=timezone.now()
        self.a_future=m.Assignment.objects.create(tenant=self.t1,course_space=self.course,title="Worksheet",instructions="Do it",due_date=now+timezone.timedelta(days=5),max_marks=Decimal("20"),created_by=self.teacher_user)
        self.a_past=m.Assignment.objects.create(tenant=self.t1,course_space=self.course,title="Old Problems",instructions="Do it",due_date=now-timezone.timedelta(days=2),max_marks=Decimal("10"),created_by=self.teacher_user)
        self.a_b=m.Assignment.objects.create(tenant=self.t1,course_space=self.course_b,title="B Worksheet",instructions="Do it",due_date=now+timezone.timedelta(days=5),max_marks=Decimal("20"),created_by=self.teacher_user)
        self.quiz=m.Quiz.objects.create(tenant=self.t1,course_space=self.course,title="Science Quiz 1")
        self.qs=[]
        for i,(opts,correct) in enumerate([(["a","b","c","d"],1),(["a","b","c","d"],2),(["a","b","c","d"],0)],1):
            self.qs.append(m.QuizQuestion.objects.create(tenant=self.t1,quiz=self.quiz,question_text=f"Q{i}?",options=opts,correct_option=correct,order=i))
        self.c=APIClient()
    def test_assignment_submission_happy_path_and_late_flag(self):
        self.c.force_authenticate(self.student_user)
        r=self.c.post("/api/v1/submissions/",{"assignment":self.a_future.pk,"submission_text":"My answers"},format="json")
        assert r.status_code==201, r.data
        assert r.data["student"]==self.stu.pk and r.data["is_late"] is False and r.data["status"]=="submitted"
        r2=self.c.post("/api/v1/submissions/",{"assignment":self.a_past.pk,"submission_text":"Late answers"},format="json")
        assert r2.status_code==201 and r2.data["is_late"] is True, r2.data
        # Resubmission before grading updates the same record
        r3=self.c.post("/api/v1/submissions/",{"assignment":self.a_future.pk,"submission_text":"Updated answers"},format="json")
        assert r3.status_code==200 and r3.data["submission_text"]=="Updated answers", r3.data
        assert m.Submission.objects.filter(tenant=self.t1,assignment=self.a_future,student=self.stu).count()==1
    def test_student_cannot_submit_for_another_or_other_section(self):
        self.c.force_authenticate(self.student_user)
        r=self.c.post("/api/v1/submissions/",{"assignment":self.a_future.pk,"student":self.stu_other.pk,"submission_text":"Not mine"},format="json")
        assert r.status_code==403, r.data
        r2=self.c.post("/api/v1/submissions/",{"assignment":self.a_b.pk,"submission_text":"Wrong section"},format="json")
        assert r2.status_code==404, r2.data
        self.c.force_authenticate(self.student2_user)
        r3=self.c.post("/api/v1/submissions/",{"assignment":self.a_future.pk,"submission_text":"Wrong section"},format="json")
        assert r3.status_code==404, r3.data
        assert m.Submission.objects.filter(tenant=self.t1).count()==0
    def test_grading_validation_and_rbac(self):
        sub=m.Submission.objects.create(tenant=self.t1,assignment=self.a_future,student=self.stu,submission_text="Answers")
        self.c.force_authenticate(self.student_user)
        r=self.c.post(f"/api/v1/submissions/{sub.pk}/grade/",{"marks_obtained":"10"},format="json")
        assert r.status_code==403, r.data
        self.c.force_authenticate(self.teacher_user)
        r2=self.c.post(f"/api/v1/submissions/{sub.pk}/grade/",{"marks_obtained":"25"},format="json")
        assert r2.status_code==400, r2.data
        r3=self.c.post(f"/api/v1/submissions/{sub.pk}/grade/",{"marks_obtained":"15","feedback":"Good work"},format="json")
        assert r3.status_code==200 and r3.data["status"]=="graded" and r3.data["feedback"]=="Good work", r3.data
        assert Decimal(r3.data["marks_obtained"])==Decimal("15")
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="submission.grade").exists()
        # Graded submissions are closed for resubmission
        self.c.force_authenticate(self.student_user)
        r4=self.c.post("/api/v1/submissions/",{"assignment":self.a_future.pk,"submission_text":"Again"},format="json")
        assert r4.status_code==400, r4.data
    def test_student_sees_own_graded_not_others(self):
        own=m.Submission.objects.create(tenant=self.t1,assignment=self.a_future,student=self.stu,submission_text="Mine")
        own.grade(Decimal("15"),"Good work",self.teacher_user)
        other=m.Submission.objects.create(tenant=self.t1,assignment=self.a_future,student=self.stu_other,submission_text="Theirs")
        other.grade(Decimal("12"),"Ok",self.teacher_user)
        self.c.force_authenticate(self.student_user)
        r=self.c.get("/api/v1/submissions/")
        ids=[x["id"] for x in r.data["results"]]; assert ids==[own.pk], ids
        r2=self.c.get(f"/api/v1/submissions/{own.pk}/"); assert r2.status_code==200 and r2.data["feedback"]=="Good work"
        r3=self.c.get(f"/api/v1/submissions/{other.pk}/"); assert r3.status_code==404, r3.status_code
    def test_quiz_autoscoring_and_answers_hidden(self):
        self.c.force_authenticate(self.student_user)
        rq=self.c.get("/api/v1/quiz-questions/")
        assert rq.status_code==200 and rq.data["count"]==3, rq.data
        for row in rq.data["results"]: assert "correct_option" not in row, row
        self.c.force_authenticate(self.teacher_user)
        rq2=self.c.get("/api/v1/quiz-questions/")
        assert all("correct_option" in row for row in rq2.data["results"])
        self.c.force_authenticate(self.student_user)
        answers={str(self.qs[0].pk):1,str(self.qs[1].pk):2,str(self.qs[2].pk):1}
        r=self.c.post("/api/v1/quiz-attempts/",{"quiz":self.quiz.pk,"answers":answers},format="json")
        assert r.status_code==201, r.data
        assert r.data["score"]==2 and r.data["total"]==3 and Decimal(r.data["percentage"])==Decimal("66.67"), r.data
        perfect={str(self.qs[0].pk):1,str(self.qs[1].pk):2,str(self.qs[2].pk):0}
        self.c.force_authenticate(self.teacher_user)
        r2=self.c.post("/api/v1/quiz-attempts/",{"quiz":self.quiz.pk,"student":self.stu_other.pk,"answers":perfect},format="json")
        assert r2.status_code==201 and r2.data["score"]==3 and Decimal(r2.data["percentage"])==Decimal("100.00"), r2.data
    def test_progress_endpoint_numbers(self):
        s1=m.Submission.objects.create(tenant=self.t1,assignment=self.a_future,student=self.stu,submission_text="A")
        s1.grade(Decimal("15"),"Good",self.teacher_user)  # 15/20 = 75%
        s2=m.Submission.objects.create(tenant=self.t1,assignment=self.a_past,student=self.stu,submission_text="B")
        s2.grade(Decimal("5"),"Half",self.teacher_user)  # 5/10 = 50% -> average 62.50
        answers={str(self.qs[0].pk):1,str(self.qs[1].pk):2,str(self.qs[2].pk):1}
        att=m.QuizAttempt(tenant=self.t1,quiz=self.quiz,student=self.stu,answers=answers); att.compute_score(); att.save()
        self.c.force_authenticate(self.student_user)
        r=self.c.get("/api/v1/lms/my-progress/")
        assert r.status_code==200, r.data
        assert r.data["lessons_total"]==2 and r.data["assignments_total"]==2, r.data
        assert r.data["assignments_submitted"]==2 and r.data["assignments_graded"]==2
        assert Decimal(r.data["average_assignment_percent"])==Decimal("62.50"), r.data
        assert len(r.data["quiz_attempts"])==1 and r.data["quiz_attempts"][0]["score"]==2 and r.data["quiz_attempts"][0]["total"]==3
    def test_cross_tenant_isolation_lms(self):
        g2sec=m.Section.objects.create(tenant=self.t2,grade=self.g2,name="A")
        subj2=m.Subject.objects.create(tenant=self.t2,name="Science",code="SCI")
        course2=m.CourseSpace.objects.create(tenant=self.t2,subject=subj2,section=g2sec,title="Karachi Science",is_published=True)
        a2=m.Assignment.objects.create(tenant=self.t2,course_space=course2,title="Karachi HW",due_date=timezone.now()+timezone.timedelta(days=3),max_marks=Decimal("10"))
        stu2=m.Student.objects.create(tenant=self.t2,admission_no="K-001",full_name="Karachi Student",grade=self.g2,section=g2sec)
        sub2=m.Submission.objects.create(tenant=self.t2,assignment=a2,student=stu2,submission_text="K")
        quiz2=m.Quiz.objects.create(tenant=self.t2,course_space=course2,title="Karachi Quiz")
        self.c.force_authenticate(self.owner)
        r=self.c.get("/api/v1/course-spaces/"); ids=[x["id"] for x in r.data["results"]]; assert course2.pk not in ids and self.course.pk in ids
        assert self.c.get(f"/api/v1/course-spaces/{course2.pk}/").status_code==404
        r2=self.c.get("/api/v1/assignments/"); assert a2.pk not in [x["id"] for x in r2.data["results"]]
        assert self.c.get(f"/api/v1/assignments/{a2.pk}/").status_code==404
        r3=self.c.get("/api/v1/submissions/"); assert sub2.pk not in [x["id"] for x in r3.data["results"]]
        assert self.c.get(f"/api/v1/submissions/{sub2.pk}/").status_code==404
        assert self.c.get(f"/api/v1/quizzes/{quiz2.pk}/").status_code==404

class OperationsTests(TestCase):
    def setUp(self):
        self.plan=m.Plan.objects.create(name="OPSPlan",max_students=100,max_staff=50)
        self.t1=m.Tenant.objects.create(name="Ops One",slug="ops-one",plan=self.plan,subscription_status="active")
        self.t2=m.Tenant.objects.create(name="Ops Two",slug="ops-two",plan=self.plan,subscription_status="active")
        self.owner=User.objects.create_user("ops_owner",password="Strong@12345"); m.Membership.objects.create(user=self.owner,tenant=self.t1,role="admin")
        self.owner2=User.objects.create_user("ops_owner2",password="Strong@12345"); m.Membership.objects.create(user=self.owner2,tenant=self.t2,role="admin")
        self.teacher_user=User.objects.create_user("ops_teacher",password="Strong@12345"); m.Membership.objects.create(user=self.teacher_user,tenant=self.t1,role="teacher")
        self.student_user=User.objects.create_user("ops_student",password="Strong@12345"); m.Membership.objects.create(user=self.student_user,tenant=self.t1,role="student")
        self.g1=m.GradeLevel.objects.create(tenant=self.t1,name="Grade 9"); self.g2=m.GradeLevel.objects.create(tenant=self.t2,name="Grade 9")
        self.sec=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="A")
        self.stu=m.Student.objects.create(tenant=self.t1,admission_no="O-001",full_name="Ops Student",grade=self.g1,section=self.sec,user=self.student_user)
        self.stu2=m.Student.objects.create(tenant=self.t1,admission_no="O-002",full_name="Second Student",grade=self.g1,section=self.sec)
        self.staff=m.Staff.objects.create(tenant=self.t1,full_name="Ops Teacher",role_type="teacher",user=self.teacher_user)
        self.c=APIClient()
    def test_transport_capacity_validation(self):
        v=m.Vehicle.objects.create(tenant=self.t1,registration="T-1",vehicle_type="van",capacity=1)
        route=m.TransportRoute.objects.create(tenant=self.t1,name="Route 1")
        m.RouteStop.objects.create(tenant=self.t1,route=route,name="Stop A",order=1)
        self.c.force_authenticate(self.owner)
        r=self.c.post("/api/v1/transport-allocations/",{"student":self.stu.pk,"route":route.pk,"vehicle":v.pk,"stop_name":"Stop A"},format="json")
        assert r.status_code==201, r.data
        r2=self.c.post("/api/v1/transport-allocations/",{"student":self.stu2.pk,"route":route.pk,"vehicle":v.pk,"stop_name":"Stop A"},format="json")
        assert r2.status_code==400, r2.data
        assert m.TransportAllocation.objects.filter(tenant=self.t1,vehicle=v).count()==1
        # Student role cannot write allocations, and sees only its own
        self.c.force_authenticate(self.student_user)
        r3=self.c.post("/api/v1/transport-allocations/",{"student":self.stu2.pk,"route":route.pk,"vehicle":v.pk},format="json")
        assert r3.status_code==403, r3.status_code
        r4=self.c.get("/api/v1/transport-allocations/")
        assert r4.data["count"]==1 and r4.data["results"][0]["student"]==self.stu.pk, r4.data
    def test_library_issue_no_copies_and_return_fine(self):
        item=m.LibraryItem.objects.create(tenant=self.t1,title="Only Copy",author="A",total_copies=1)
        today=timezone.localdate()
        self.c.force_authenticate(self.teacher_user)  # teacher may issue (librarian duty)
        r=self.c.post("/api/v1/loans/",{"item":item.pk,"student":self.stu.pk,"issue_date":str(today-timezone.timedelta(days=12)),"due_date":str(today-timezone.timedelta(days=5))},format="json")
        assert r.status_code==201, r.data
        loan_id=r.data["id"]
        assert r.data["status"]=="overdue" and r.data["is_overdue"] is True, r.data
        # No copies left -> second issue rejected
        r2=self.c.post("/api/v1/loans/",{"item":item.pk,"student":self.stu2.pk,"issue_date":str(today),"due_date":str(today+timezone.timedelta(days=7))},format="json")
        assert r2.status_code==400, r2.data
        assert m.Loan.objects.filter(tenant=self.t1,item=item).count()==1
        # Return today: 5 days late x PKR 10/day = PKR 50.00 exact
        r3=self.c.post(f"/api/v1/loans/{loan_id}/return/",{},format="json")
        assert r3.status_code==200, r3.data
        assert Decimal(r3.data["fine_amount"])==Decimal("50.00"), r3.data
        assert r3.data["status"]=="returned" and r3.data["return_date"]==str(today), r3.data
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="library.issue").exists()
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="library.return").exists()
        # Copies available again after return
        assert item.copies_available==1
    def test_inventory_over_issue_rejected_and_low_stock(self):
        item=m.InventoryItem.objects.create(tenant=self.t1,name="Paper",category="Stationery",low_stock_threshold=5)
        self.c.force_authenticate(self.owner)
        r=self.c.post("/api/v1/stock-movements/",{"item":item.pk,"movement_type":"in","quantity":10,"reason":"Purchase"},format="json")
        assert r.status_code==201, r.data
        item.refresh_from_db(); assert item.quantity==10 and item.is_low_stock is False
        r2=self.c.post("/api/v1/stock-movements/",{"item":item.pk,"movement_type":"out","quantity":11,"reason":"Too many"},format="json")
        assert r2.status_code==400, r2.data
        item.refresh_from_db(); assert item.quantity==10
        r3=self.c.post("/api/v1/stock-movements/",{"item":item.pk,"movement_type":"out","quantity":6,"reason":"Printing"},format="json")
        assert r3.status_code==201, r3.data
        item.refresh_from_db(); assert item.quantity==4 and item.is_low_stock is True
        rg=self.c.get(f"/api/v1/inventory-items/{item.pk}/")
        assert rg.data["quantity"]==4 and rg.data["is_low_stock"] is True, rg.data
        # Quantity cannot be edited directly on the item (movements only)
        rp=self.c.patch(f"/api/v1/inventory-items/{item.pk}/",{"quantity":999},format="json")
        item.refresh_from_db(); assert item.quantity==4
    def test_hostel_room_capacity_and_one_active_per_student(self):
        hostel=m.Hostel.objects.create(tenant=self.t1,name="Boys Hostel",gender="boys")
        room=m.HostelRoom.objects.create(tenant=self.t1,hostel=hostel,room_number="101",capacity=1)
        room2=m.HostelRoom.objects.create(tenant=self.t1,hostel=hostel,room_number="102",capacity=2)
        self.c.force_authenticate(self.owner)
        r=self.c.post("/api/v1/room-allocations/",{"room":room.pk,"student":self.stu.pk,"check_in":str(timezone.localdate())},format="json")
        assert r.status_code==201, r.data
        # Room full -> second student rejected
        r2=self.c.post("/api/v1/room-allocations/",{"room":room.pk,"student":self.stu2.pk,"check_in":str(timezone.localdate())},format="json")
        assert r2.status_code==400, r2.data
        # Same student cannot hold a second active allocation in another room
        r3=self.c.post("/api/v1/room-allocations/",{"room":room2.pk,"student":self.stu.pk,"check_in":str(timezone.localdate())},format="json")
        assert r3.status_code==400, r3.data
        assert m.RoomAllocation.objects.filter(tenant=self.t1,check_out__isnull=True).count()==1
        rg=self.c.get(f"/api/v1/hostel-rooms/{room.pk}/")
        assert rg.data["occupancy"]==1 and rg.data["available_beds"]==0, rg.data
    def test_certificate_verify_revoke_and_serial_uniqueness(self):
        tmpl=m.CertificateTemplate.objects.create(tenant=self.t1,name="Merit Certificate",cert_type="merit")
        self.c.force_authenticate(self.owner)
        r=self.c.post("/api/v1/certificates/",{"template":tmpl.pk,"student":self.stu.pk},format="json")
        assert r.status_code==201, r.data
        cert1=r.data; assert cert1["serial_number"] and cert1["verification_code"] and cert1["is_valid"] is True, cert1
        r2=self.c.post("/api/v1/certificates/",{"template":tmpl.pk,"student":self.stu2.pk},format="json")
        assert r2.status_code==201 and r2.data["serial_number"]!=cert1["serial_number"], r2.data
        assert r2.data["verification_code"]!=cert1["verification_code"]
        rv=self.c.get(f"/api/v1/certificates/verify/?code={cert1['verification_code']}")
        assert rv.status_code==200 and rv.data["valid"] is True and rv.data["serial_number"]==cert1["serial_number"], rv.data
        assert rv.data["student_name"]=="Ops Student" and "admission_no" not in rv.data
        # Teacher cannot revoke
        self.c.force_authenticate(self.teacher_user)
        rr0=self.c.post(f"/api/v1/certificates/{cert1['id']}/revoke/",{},format="json")
        assert rr0.status_code==403, rr0.status_code
        # Owner revokes -> verify now reports invalid
        self.c.force_authenticate(self.owner)
        rr=self.c.post(f"/api/v1/certificates/{cert1['id']}/revoke/",{},format="json")
        assert rr.status_code==200 and rr.data["status"]=="revoked", rr.data
        rv2=self.c.get(f"/api/v1/certificates/verify/?code={cert1['verification_code']}")
        assert rv2.status_code==200 and rv2.data["valid"] is False and rv2.data["status"]=="revoked", rv2.data
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="certificate.revoke").exists()
        # Unknown code -> 404 + valid False
        rv3=self.c.get("/api/v1/certificates/verify/?code=NOPE123")
        assert rv3.status_code==404 and rv3.data["valid"] is False, rv3.data
    def test_cross_tenant_isolation_operations(self):
        v2=m.Vehicle.objects.create(tenant=self.t2,registration="K-9",vehicle_type="bus",capacity=40)
        item2=m.LibraryItem.objects.create(tenant=self.t2,title="Karachi Book",total_copies=2)
        inv2=m.InventoryItem.objects.create(tenant=self.t2,name="Karachi Item")
        hostel2=m.Hostel.objects.create(tenant=self.t2,name="Karachi Hostel")
        tmpl2=m.CertificateTemplate.objects.create(tenant=self.t2,name="Karachi Cert",cert_type="merit")
        stu2=m.Student.objects.create(tenant=self.t2,admission_no="K-001",full_name="Karachi Student",grade=self.g2)
        cert2=m.IssuedCertificate.objects.create(tenant=self.t2,template=tmpl2,student=stu2)
        v1=m.Vehicle.objects.create(tenant=self.t1,registration="L-1",vehicle_type="bus",capacity=40)
        self.c.force_authenticate(self.owner)
        r=self.c.get("/api/v1/vehicles/"); ids=[x["id"] for x in r.data["results"]]; assert v1.pk in ids and v2.pk not in ids
        assert self.c.get(f"/api/v1/vehicles/{v2.pk}/").status_code==404
        assert self.c.get(f"/api/v1/library-items/{item2.pk}/").status_code==404
        assert self.c.get(f"/api/v1/inventory-items/{inv2.pk}/").status_code==404
        assert self.c.get(f"/api/v1/hostels/{hostel2.pk}/").status_code==404
        assert self.c.get(f"/api/v1/certificates/{cert2.pk}/").status_code==404
        r2=self.c.get("/api/v1/certificates/"); assert cert2.pk not in [x["id"] for x in r2.data["results"]]
        # Verify is tenant-scoped: the other tenant's code is not verifiable here
        rv=self.c.get(f"/api/v1/certificates/verify/?code={cert2.verification_code}")
        assert rv.status_code==404 and rv.data["valid"] is False, rv.data
        rs=self.c.get("/api/v1/operations/stats/")
        assert rs.status_code==200 and rs.data["vehicles"]==1 and rs.data["certificates_issued"]==0, rs.data

class TimetablePayrollTests(TestCase):
    def setUp(self):
        self.plan=m.Plan.objects.create(name="TPPlan",max_students=100,max_staff=50)
        self.t1=m.Tenant.objects.create(name="TP One",slug="tp-one",plan=self.plan,subscription_status="active")
        self.t2=m.Tenant.objects.create(name="TP Two",slug="tp-two",plan=self.plan,subscription_status="active")
        self.owner=User.objects.create_user("tp_owner",password="Strong@12345"); m.Membership.objects.create(user=self.owner,tenant=self.t1,role="admin")
        self.owner2=User.objects.create_user("tp_owner2",password="Strong@12345"); m.Membership.objects.create(user=self.owner2,tenant=self.t2,role="admin")
        self.teacher_user=User.objects.create_user("tp_teacher",password="Strong@12345"); m.Membership.objects.create(user=self.teacher_user,tenant=self.t1,role="teacher")
        self.yr=m.AcademicYear.objects.create(tenant=self.t1,name="2026-27",start_date="2026-08-01",end_date="2027-05-31",is_current=True)
        self.g1=m.GradeLevel.objects.create(tenant=self.t1,name="Grade 9"); self.g2=m.GradeLevel.objects.create(tenant=self.t2,name="Grade 9")
        self.secA=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="A"); self.secB=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="B")
        self.sub=m.Subject.objects.create(tenant=self.t1,name="Mathematics",code="MATH")
        self.teach1=m.Staff.objects.create(tenant=self.t1,full_name="Ayesha Khan",role_type="teacher")
        self.teach2=m.Staff.objects.create(tenant=self.t1,full_name="Imran Sheikh",role_type="teacher")
        self.room1=m.Room.objects.create(tenant=self.t1,name="Classroom 101",code="R-101",capacity=40)
        self.room2=m.Room.objects.create(tenant=self.t1,name="Classroom 102",code="R-102",capacity=30)
        self.c=APIClient(); self.c.force_authenticate(self.owner)
        self.slot=m.TimetableSlot.objects.create(tenant=self.t1,section=self.secA,subject=self.sub,teacher=self.teach1,room=self.room1,academic_year=self.yr,weekday=0,period_number=1,start_time="08:00",end_time="08:45")
    def _post_slot(self,**over):
        data={"section":self.secB.pk,"subject":self.sub.pk,"teacher":self.teach2.pk,"room":self.room2.pk,"weekday":0,"period_number":1,"start_time":"08:15","end_time":"09:00"}
        data.update(over); return self.c.post("/api/v1/timetable-slots/",data,format="json")
    def test_teacher_double_booking_rejected(self):
        r=self._post_slot(teacher=self.teach1.pk)
        assert r.status_code==400, r.data
        assert "teacher" in str(r.data).lower()
    def test_room_conflict_rejected(self):
        r=self._post_slot(room=self.room1.pk)
        assert r.status_code==400, r.data
        assert "room" in str(r.data).lower()
    def test_section_conflict_rejected(self):
        r=self._post_slot(section=self.secA.pk)
        assert r.status_code==400, r.data
        assert "section" in str(r.data).lower()
    def test_valid_slot_creation_succeeds(self):
        r=self._post_slot(start_time="09:00",end_time="09:45",period_number=2)
        assert r.status_code==201, r.data
        r2=self.c.get(f"/api/v1/timetable/by-section/{self.secB.pk}/")
        assert r2.status_code==200 and len(r2.data["slots"])==1
    def _salary(self,basic="80000"):
        hra=m.SalaryComponent.objects.create(tenant=self.t1,name="HRA",component_type="allowance",calc_type="percent",amount=Decimal("30"))
        tr=m.SalaryComponent.objects.create(tenant=self.t1,name="Transport",component_type="allowance",calc_type="fixed",amount=Decimal("5000"))
        pf=m.SalaryComponent.objects.create(tenant=self.t1,name="PF",component_type="deduction",calc_type="percent",amount=Decimal("5"))
        tax=m.SalaryComponent.objects.create(tenant=self.t1,name="Tax",component_type="deduction",calc_type="fixed",amount=Decimal("3000"))
        ss=m.StaffSalary.objects.create(tenant=self.t1,staff=self.teach1,basic_salary=Decimal(basic)); ss.components.set([hra,tr,pf,tax]); return ss
    def test_payroll_calculation_correct_decimal(self):
        self._salary()
        period=m.PayrollPeriod.objects.create(tenant=self.t1,month=12,year=2026)
        r=self.c.post(f"/api/v1/payroll-periods/{period.pk}/generate/")
        assert r.status_code==200 and r.data["payslips_created"]==1, r.data
        slip=m.Payslip.objects.get(tenant=self.t1,period=period,staff=self.teach1)
        # basic 80000 + HRA 24000 + transport 5000 = gross 109000; deductions PF 4000 + tax 3000 = 7000; net 102000
        assert slip.allowances_total==Decimal("29000.00") and slip.deductions_total==Decimal("7000.00")
        assert slip.gross_pay==Decimal("109000.00") and slip.net_pay==Decimal("102000.00"), slip.net_pay
        r2=self.c.post(f"/api/v1/payroll-periods/{period.pk}/approve/")
        assert r2.status_code==200 and r2.data["status"]=="approved"
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="payroll.generate").exists()
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="payroll.approve").exists()
    def test_payroll_rbac_teacher_forbidden(self):
        period=m.PayrollPeriod.objects.create(tenant=self.t1,month=11,year=2026)
        self.c.force_authenticate(self.teacher_user)
        r=self.c.post(f"/api/v1/payroll-periods/{period.pk}/generate/"); assert r.status_code==403, r.status_code
        r2=self.c.post(f"/api/v1/payroll-periods/{period.pk}/approve/"); assert r2.status_code==403, r2.status_code
        r3=self.c.post("/api/v1/payroll-periods/",{"month":1,"year":2027},format="json"); assert r3.status_code==403, r3.status_code
    def test_cross_tenant_isolation_timetable_and_payslip(self):
        # tenant2 slot + payslip
        sec2=m.Section.objects.create(tenant=self.t2,grade=self.g2,name="A")
        sub2=m.Subject.objects.create(tenant=self.t2,name="Mathematics",code="MATH")
        st2=m.Staff.objects.create(tenant=self.t2,full_name="Karachi Teacher",role_type="teacher")
        rm2=m.Room.objects.create(tenant=self.t2,name="Room K",code="K-1",capacity=20)
        slot2=m.TimetableSlot.objects.create(tenant=self.t2,section=sec2,subject=sub2,teacher=st2,room=rm2,weekday=1,period_number=1,start_time="08:00",end_time="08:45")
        per2=m.PayrollPeriod.objects.create(tenant=self.t2,month=12,year=2026)
        slip2=m.Payslip.objects.create(tenant=self.t2,period=per2,staff=st2,basic_salary=Decimal("50000"),allowances_total=Decimal("0"),deductions_total=Decimal("0"),gross_pay=Decimal("50000"),net_pay=Decimal("50000"))
        r=self.c.get("/api/v1/timetable-slots/"); ids=[x["id"] for x in r.data["results"]]; assert slot2.pk not in ids and self.slot.pk in ids
        r2=self.c.get(f"/api/v1/timetable-slots/{slot2.pk}/"); assert r2.status_code==404
        r3=self.c.get("/api/v1/payslips/"); ids3=[x["id"] for x in r3.data["results"]]; assert slip2.pk not in ids3
        r4=self.c.get(f"/api/v1/payslips/{slip2.pk}/"); assert r4.status_code==404
        r5=self.c.get(f"/api/v1/timetable/by-section/{sec2.pk}/"); assert r5.status_code==404

class AIPlatformTests(TestCase):
    def setUp(self):
        self.plan=m.Plan.objects.create(name="AIPlan",max_students=100,max_staff=50)
        self.t1=m.Tenant.objects.create(name="AI One",slug="ai-one",plan=self.plan,subscription_status="active")
        self.t2=m.Tenant.objects.create(name="AI Two",slug="ai-two",plan=self.plan,subscription_status="active")
        self.owner=User.objects.create_user("ai_owner",password="Strong@12345"); m.Membership.objects.create(user=self.owner,tenant=self.t1,role="admin")
        self.owner2=User.objects.create_user("ai_owner2",password="Strong@12345"); m.Membership.objects.create(user=self.owner2,tenant=self.t2,role="admin")
        self.accountant=User.objects.create_user("ai_acc",password="Strong@12345"); m.Membership.objects.create(user=self.accountant,tenant=self.t1,role="accountant")
        self.student_user=User.objects.create_user("ai_student",password="Strong@12345"); m.Membership.objects.create(user=self.student_user,tenant=self.t1,role="student")
        self.g1=m.GradeLevel.objects.create(tenant=self.t1,name="Grade 9"); self.g2=m.GradeLevel.objects.create(tenant=self.t2,name="Grade 9")
        self.sec=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="A")
        self.own=m.Student.objects.create(tenant=self.t1,admission_no="AI-001",full_name="Risk Student",grade=self.g1,section=self.sec,user=self.student_user)
        self.other=m.Student.objects.create(tenant=self.t1,admission_no="AI-002",full_name="Safe Student",grade=self.g1,section=self.sec)
        self.stu2=m.Student.objects.create(tenant=self.t2,admission_no="AI-201",full_name="Other Tenant Student",grade=self.g2)
        today=timezone.localdate()
        for i in range(4):
            sess=m.AttendanceSession.objects.create(tenant=self.t1,grade=self.g1,section=self.sec,date=today-timezone.timedelta(days=i+1))
            m.AttendanceRecord.objects.create(tenant=self.t1,session=sess,student=self.own,status="present" if i<2 else "absent")
            m.AttendanceRecord.objects.create(tenant=self.t1,session=sess,student=self.other,status="present")
        sess2=m.AttendanceSession.objects.create(tenant=self.t2,grade=self.g2,date=today)
        m.AttendanceRecord.objects.create(tenant=self.t2,session=sess2,student=self.stu2,status="present")
        inv=m.Invoice.objects.create(tenant=self.t1,student=self.own,issue_date=today-timezone.timedelta(days=10),due_date=today-timezone.timedelta(days=1))
        m.InvoiceLine.objects.create(tenant=self.t1,invoice=inv,description="Tuition",amount=Decimal("10000"))
        inv2=m.Invoice.objects.create(tenant=self.t1,student=self.other,issue_date=today-timezone.timedelta(days=10),due_date=today-timezone.timedelta(days=1))
        m.InvoiceLine.objects.create(tenant=self.t1,invoice=inv2,description="Tuition",amount=Decimal("5000"))
        m.Payment.objects.create(tenant=self.t1,invoice=inv2,amount=Decimal("5000"),method="cash")
        self.exam=m.Exam.objects.create(tenant=self.t1,name="AI Test Exam",status="published")
        m.StudentResult.objects.create(tenant=self.t1,exam=self.exam,student=self.own,section=self.sec,total_obtained=Decimal("60"),total_max=Decimal("100"),percentage=Decimal("60.00"),overall_grade="C",gpa=Decimal("2.50"),passed=True,rank=2,status="published")
        m.StudentResult.objects.create(tenant=self.t1,exam=self.exam,student=self.other,section=self.sec,total_obtained=Decimal("95"),total_max=Decimal("100"),percentage=Decimal("95.00"),overall_grade="A+",gpa=Decimal("4.00"),passed=True,rank=1,status="published")
        item=m.LibraryItem.objects.create(tenant=self.t1,title="AI Book",total_copies=2)
        m.Loan.objects.create(tenant=self.t1,item=item,student=self.own,issue_date=today-timezone.timedelta(days=10),due_date=today-timezone.timedelta(days=1))
        staff=m.Staff.objects.create(tenant=self.t1,full_name="AI Teacher",role_type="teacher")
        period=m.PayrollPeriod.objects.create(tenant=self.t1,month=12,year=2026,status="approved")
        m.Payslip.objects.create(tenant=self.t1,period=period,staff=staff,basic_salary=Decimal("80000"),gross_pay=Decimal("90000"),net_pay=Decimal("85000"))
        self.c=APIClient()
    def test_ai_attendance_and_fee_answers_are_tenant_scoped_and_logged(self):
        self.c.force_authenticate(self.owner)
        r=self.c.post("/api/v1/ai/ask/",{"question":"What is the attendance summary?"},format="json")
        assert r.status_code==200, r.data
        assert r.data["intent"]=="attendance_summary" and r.data["data"]["records"]==8 and r.data["data"]["attendance_percent"]=="75.00", r.data
        assert r.data["sources"]==["AttendanceSession","AttendanceRecord"]
        r2=self.c.post("/api/v1/ai/ask/",{"question":"What is the fee collection summary?"},format="json")
        assert r2.data["data"]["collected"]=="5000.00" and r2.data["data"]["balance_due"]=="10000.00" and r2.data["data"]["overdue_balance"]=="10000.00", r2.data
        assert m.AIQueryLog.objects.filter(tenant=self.t1,status="answered").count()==2
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="ai.ask").count()==2
    def test_ai_accountant_blocked_from_results_and_top_students(self):
        self.c.force_authenticate(self.accountant)
        r=self.c.post("/api/v1/ai/ask/",{"question":"Show the latest results summary."},format="json")
        assert r.status_code==403 and r.data["status"]=="denied", r.data
        r2=self.c.post("/api/v1/ai/ask/",{"question":"Who are the top students?"},format="json")
        assert r2.status_code==403 and r2.data["intent"]=="top_students", r2.data
        assert m.AIQueryLog.objects.filter(tenant=self.t1,user=self.accountant,status="denied").count()==2
        r3=self.c.post("/api/v1/ai/ask/",{"question":"What is the staff and payroll summary?"},format="json")
        assert r3.status_code==200 and r3.data["data"]["net_pay"]=="85000.00", r3.data
    def test_ai_student_only_own_data_and_other_student_denied(self):
        self.c.force_authenticate(self.student_user)
        r=self.c.post("/api/v1/ai/ask/",{"question":"What is my attendance summary?"},format="json")
        assert r.status_code==200 and r.data["data"]["records"]==4 and r.data["data"]["attendance_percent"]=="50.00", r.data
        r2=self.c.post("/api/v1/ai/ask/",{"question":"What are my fees and dues?"},format="json")
        assert r2.status_code==200 and r2.data["data"]["invoice_count"]==1 and r2.data["data"]["balance_due"]=="10000.00", r2.data
        r3=self.c.post("/api/v1/ai/ask/",{"question":"Show marks for Safe Student"},format="json")
        assert r3.status_code==403 and r3.data["status"]=="denied", r3.data
        r4=self.c.post("/api/v1/ai/ask/",{"question":"Who are the top students?"},format="json")
        assert r4.status_code==403, r4.data
    def test_ai_unsupported_question_is_honest_and_logged(self):
        self.c.force_authenticate(self.owner)
        r=self.c.post("/api/v1/ai/ask/",{"question":"Write a poem about the moon"},format="json")
        assert r.status_code==200 and r.data["status"]=="unsupported" and r.data["intent"]=="unsupported", r.data
        assert "What is the attendance summary?" in r.data["supported_questions"]
        assert m.AIQueryLog.objects.filter(tenant=self.t1,status="unsupported",intent="unsupported").exists()
    def test_ai_insights_and_at_risk_exact(self):
        self.c.force_authenticate(self.owner)
        r=self.c.get("/api/v1/ai/at-risk/")
        assert r.status_code==200 and r.data["count"]==1, r.data
        row=r.data["students"][0]
        assert row["student_id"]==self.own.pk and row["attendance_percent"]=="50.00" and row["overdue_balance"]=="10000.00", row
        assert len(row["reasons"])==2
        r2=self.c.get("/api/v1/ai/insights/")
        codes={x["code"] for x in r2.data["insights"]}
        assert {"low_attendance","fees_overdue","library_overdue"}.issubset(codes), r2.data
    def test_ai_cross_tenant_ask_uses_other_tenant_only(self):
        self.c.force_authenticate(self.owner2)
        r=self.c.post("/api/v1/ai/ask/",{"question":"What is the attendance summary?"},format="json")
        assert r.status_code==200 and r.data["data"]["records"]==1 and r.data["data"]["attendance_percent"]=="100.00", r.data
        assert m.AIQueryLog.objects.filter(tenant=self.t2).count()==1
        assert m.AIQueryLog.objects.filter(tenant=self.t1).count()==0

class IntegrationsMobileTests(TestCase):
    def setUp(self):
        self.plan=m.Plan.objects.create(name="INTPlan",max_students=100,max_staff=50)
        self.t1=m.Tenant.objects.create(name="Integration One",slug="int-one",plan=self.plan,subscription_status="active")
        self.t2=m.Tenant.objects.create(name="Integration Two",slug="int-two",plan=self.plan,subscription_status="active")
        self.owner=User.objects.create_user("int_owner",password="Strong@12345"); m.Membership.objects.create(user=self.owner,tenant=self.t1,role="admin")
        self.owner2=User.objects.create_user("int_owner2",password="Strong@12345"); m.Membership.objects.create(user=self.owner2,tenant=self.t2,role="admin")
        self.teacher_user=User.objects.create_user("int_teacher",password="Strong@12345"); m.Membership.objects.create(user=self.teacher_user,tenant=self.t1,role="teacher")
        self.student_user=User.objects.create_user("int_student",password="Strong@12345"); m.Membership.objects.create(user=self.student_user,tenant=self.t1,role="student")
        self.g1=m.GradeLevel.objects.create(tenant=self.t1,name="Grade 9"); self.g2=m.GradeLevel.objects.create(tenant=self.t2,name="Grade 9")
        self.secA=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="A"); self.secB=m.Section.objects.create(tenant=self.t1,grade=self.g1,name="B")
        self.stu=m.Student.objects.create(tenant=self.t1,admission_no="I-001",full_name="Integration Student",grade=self.g1,section=self.secA,user=self.student_user)
        self.stu_b=m.Student.objects.create(tenant=self.t1,admission_no="I-002",full_name="Section B Student",grade=self.g1,section=self.secB)
        self.stu2=m.Student.objects.create(tenant=self.t2,admission_no="I-201",full_name="Other Tenant Student",grade=self.g2)
        guardian=m.Guardian.objects.create(tenant=self.t1,full_name="Integration Guardian",phone="0300-1111111",email="guardian@example.com")
        m.GuardianStudentLink.objects.create(tenant=self.t1,guardian=guardian,student=self.stu,relation="Father")
        today=timezone.localdate()
        inv=m.Invoice.objects.create(tenant=self.t1,student=self.stu,issue_date=today,due_date=today)
        m.InvoiceLine.objects.create(tenant=self.t1,invoice=inv,description="Tuition",amount=Decimal("17000"))
        exam=m.Exam.objects.create(tenant=self.t1,name="Integration Exam",status="published")
        m.StudentResult.objects.create(tenant=self.t1,exam=exam,student=self.stu,section=self.secA,total_obtained=Decimal("90"),total_max=Decimal("100"),percentage=Decimal("90.00"),overall_grade="A+",gpa=Decimal("4.00"),passed=True,status="published")
        self.c=APIClient()
    def test_integration_config_secrets_are_masked_in_api(self):
        self.c.force_authenticate(self.owner)
        payload={"channel":"sms","provider_name":"Example SMS","is_enabled":True,"config":{"api_key":"real-secret-value","sender":"EDUCORE","nested":{"password":"hidden-password","host":"sms.example.local"}}}
        r=self.c.post("/api/v1/integrations/configs/",payload,format="json")
        assert r.status_code==201, r.data
        assert r.data["config"]["api_key"]=="***" and r.data["config"]["nested"]["password"]=="***", r.data
        assert r.data["config"]["sender"]=="EDUCORE" and r.data["config"]["nested"]["host"]=="sms.example.local"
        obj=m.IntegrationConfig.objects.get(tenant=self.t1,channel="sms")
        assert obj.config["api_key"]=="real-secret-value" and obj.config["nested"]["password"]=="hidden-password"
        r2=self.c.get("/api/v1/integrations/configs/")
        assert "real-secret-value" not in str(r2.data) and "hidden-password" not in str(r2.data)
    def test_templated_message_is_queued_and_dispatch_is_honestly_not_sent(self):
        self.c.force_authenticate(self.owner)
        r=self.c.post("/api/v1/integrations/send/",{"channel":"whatsapp","template":"fee_reminder","student":self.stu.pk},format="json")
        assert r.status_code==201, r.data
        assert r.data["recipient"]=="0300-1111111" and r.data["status"]=="queued" and r.data["delivery_state"]=="queued_not_sent", r.data
        assert "Balance due: PKR 17000.00" in r.data["body"], r.data
        msg_id=r.data["id"]
        r2=self.c.post(f"/api/v1/integrations/messages/{msg_id}/dispatch/",{},format="json")
        assert r2.status_code==200 and r2.data["status"]=="stubbed_not_sent" and r2.data["delivery_state"]=="not_sent", r2.data
        assert "nothing was sent" in r2.data["note"].lower()
        msg=m.OutboundMessage.objects.get(pk=msg_id); assert msg.status=="stubbed_not_sent" and msg.dispatched_at is not None
        r3=self.c.post(f"/api/v1/integrations/messages/{msg_id}/dispatch/",{},format="json")
        assert r3.status_code==400, r3.data
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="integration.queue").exists()
        assert m.AuditEvent.objects.filter(tenant=self.t1,action="integration.dispatch_stub").exists()
    def test_qr_checkin_valid_invalid_duplicate_and_section(self):
        today=timezone.localdate()
        qr=m.QRAttendanceSession.objects.create(tenant=self.t1,section=self.secA,date=today,token="valid-token-123",created_by=self.teacher_user)
        self.c.force_authenticate(self.teacher_user)
        r=self.c.post("/api/v1/qr-attendance/check-in/",{"token":"valid-token-123","student":self.stu.pk},format="json")
        assert r.status_code==201 and r.data["status"]=="present", r.data
        assert m.AttendanceRecord.objects.filter(tenant=self.t1,student=self.stu,status="present").count()==1
        r2=self.c.post("/api/v1/qr-attendance/check-in/",{"token":"valid-token-123","student":self.stu.pk},format="json")
        assert r2.status_code==400 and "Duplicate" in r2.data["detail"], r2.data
        r3=self.c.post("/api/v1/qr-attendance/check-in/",{"token":"wrong-token","student":self.stu.pk},format="json")
        assert r3.status_code==404, r3.data
        r4=self.c.post("/api/v1/qr-attendance/check-in/",{"token":"valid-token-123","student":self.stu_b.pk},format="json")
        assert r4.status_code==400 and "section" in r4.data["detail"].lower(), r4.data
        qr2=m.QRAttendanceSession.objects.create(tenant=self.t1,section=self.secA,date=today+timezone.timedelta(days=1),token="student-token-456",created_by=self.teacher_user)
        self.c.force_authenticate(self.student_user)
        r5=self.c.post("/api/v1/qr-attendance/check-in/",{"token":"student-token-456","student":self.stu_b.pk},format="json")
        assert r5.status_code==403, r5.data
        r6=self.c.post("/api/v1/qr-attendance/check-in/",{"token":"student-token-456","student":self.stu.pk},format="json")
        assert r6.status_code==201, r6.data
    def test_events_crud_and_cross_tenant_isolation(self):
        self.c.force_authenticate(self.owner)
        starts=timezone.now()+timezone.timedelta(days=2)
        r=self.c.post("/api/v1/events/",{"title":"Tenant One Event","starts_at":starts.isoformat(),"ends_at":(starts+timezone.timedelta(hours=1)).isoformat(),"attendees":"Parents","location":"Hall"},format="json")
        assert r.status_code==201, r.data
        event_id=r.data["id"]
        r2=self.c.get("/api/v1/events/"); assert event_id in [x["id"] for x in r2.data["results"]]
        self.c.force_authenticate(self.owner2)
        r3=self.c.get("/api/v1/events/"); assert event_id not in [x["id"] for x in r3.data["results"]]
        assert self.c.get(f"/api/v1/events/{event_id}/").status_code==404
    def test_pwa_manifest_service_worker_and_dashboard_tags(self):
        self.client.force_login(self.owner)  # root sends each role to its own portal (redesign, 13 Dec 2026)
        r=self.client.get("/",follow=True)
        assert r.status_code==200 and b'rel="manifest"' in r.content and b'name="theme-color"' in r.content and b"service-worker.js" in r.content
        r2=self.client.get("/manifest.json")
        assert r2.status_code==200 and r2.json()["name"]=="EduCore AI" and r2.json()["display"]=="standalone", r2.content
        r3=self.client.get("/service-worker.js")
        assert r3.status_code==200 and b"educore-ai-v1" in r3.content and r3["Service-Worker-Allowed"]=="/"
        from django.contrib.staticfiles import finders
        assert finders.find("core/manifest.json") is not None
        assert finders.find("core/service-worker.js") is not None
        assert finders.find("core/icons/icon-192.png") is not None

class TenantIsolationSweepTests(TestCase):
    """Phase 8: iterate every tenant-owned list endpoint as tenant B's owner and
    assert that no tenant A record leaks (list or detail)."""
    def setUp(self):
        self.plan=m.Plan.objects.create(name="SWEEPPlan",max_students=500,max_staff=100)
        self.ta=m.Tenant.objects.create(name="Sweep A",slug="sweep-a",plan=self.plan,subscription_status="active")
        self.tb=m.Tenant.objects.create(name="Sweep B",slug="sweep-b",plan=self.plan,subscription_status="active")
        self.owner_a=User.objects.create_user("sweep_owner_a",password="Strong@12345"); m.Membership.objects.create(user=self.owner_a,tenant=self.ta,role="admin")
        self.owner_b=User.objects.create_user("sweep_owner_b",password="Strong@12345"); m.Membership.objects.create(user=self.owner_b,tenant=self.tb,role="admin")
        t=self.ta; today=timezone.localdate(); now=timezone.now()
        def mk(model,**kw): return model.objects.create(tenant=t,**kw)
        self.grade=mk(m.GradeLevel,name="Grade 9"); self.sec=mk(m.Section,grade=self.grade,name="A")
        self.subj=mk(m.Subject,name="Mathematics",code="MATH"); self.campus=mk(m.Campus,name="Main Campus",city="Lahore")
        self.year=mk(m.AcademicYear,name="2026-27",start_date=today,end_date=today+timezone.timedelta(days=300),is_current=True)
        self.staff=mk(m.Staff,full_name="Sweep Teacher",role_type="teacher")
        self.guardian=mk(m.Guardian,full_name="Sweep Guardian",phone="0300-9999999")
        self.student=mk(m.Student,admission_no="SW-001",full_name="Sweep Student",grade=self.grade,section=self.sec)
        link=mk(m.GuardianStudentLink,guardian=self.guardian,student=self.student)
        admission=mk(m.AdmissionApplication,applicant_name="Sweep Applicant",grade=self.grade)
        att_sess=mk(m.AttendanceSession,grade=self.grade,section=self.sec,date=today)
        att_rec=mk(m.AttendanceRecord,session=att_sess,student=self.student,status="present")
        fee_struct=mk(m.FeeStructure,grade=self.grade,name="Monthly Fees",academic_year=self.year)
        fee_item=mk(m.FeeItem,structure=fee_struct,name="Tuition",amount=Decimal("1000"))
        invoice=mk(m.Invoice,student=self.student,issue_date=today,due_date=today)
        inv_line=mk(m.InvoiceLine,invoice=invoice,description="Tuition",amount=Decimal("1000"))
        payment=mk(m.Payment,invoice=invoice,amount=Decimal("400"),method="cash")
        announcement=mk(m.Announcement,title="Sweep Notice",body="Hello")
        audit=mk(m.AuditEvent,actor=self.owner_a,action="sweep.test",target_type="Student",target_id=str(self.student.pk))
        room=mk(m.Room,name="Room 1",code="SW-1",capacity=30)
        avail=mk(m.TeacherAvailability,staff=self.staff,weekday=0,start_time="08:00",end_time="14:00")
        slot=mk(m.TimetableSlot,section=self.sec,subject=self.subj,teacher=self.staff,room=room,academic_year=self.year,weekday=0,period_number=1,start_time="08:00",end_time="08:45")
        comp=mk(m.SalaryComponent,name="Sweep Allowance",component_type="allowance",calc_type="fixed",amount=Decimal("100"))
        salary=mk(m.StaffSalary,staff=self.staff,basic_salary=Decimal("50000"))
        period=mk(m.PayrollPeriod,month=12,year=2026)
        payslip=mk(m.Payslip,period=period,staff=self.staff,basic_salary=Decimal("50000"),gross_pay=Decimal("50000"),net_pay=Decimal("50000"))
        scale=mk(m.GradeScale,name="Sweep Scale",is_default=True)
        band=mk(m.GradeBand,scale=scale,grade="A",min_percent=Decimal("80"),max_percent=Decimal("100"),gpa=Decimal("3.70"))
        exam=mk(m.Exam,name="Sweep Exam")
        exam_subj=mk(m.ExamSubject,exam=exam,subject=self.subj,section=self.sec)
        mark=mk(m.Mark,exam_subject=exam_subj,student=self.student,marks_obtained=Decimal("90"))
        result=mk(m.StudentResult,exam=exam,student=self.student,section=self.sec,total_obtained=Decimal("90"),total_max=Decimal("100"),percentage=Decimal("90.00"),overall_grade="A",gpa=Decimal("3.70"),passed=True,status="published")
        course=mk(m.CourseSpace,subject=self.subj,section=self.sec,teacher=self.staff,title="Sweep Course",is_published=True)
        module=mk(m.LearningModule,course_space=course,title="Sweep Module",order=1)
        lesson=mk(m.Lesson,module=module,title="Sweep Lesson",order=1)
        assignment=mk(m.Assignment,course_space=course,title="Sweep Assignment",due_date=now+timezone.timedelta(days=3),max_marks=Decimal("10"))
        submission=mk(m.Submission,assignment=assignment,student=self.student,submission_text="Work")
        quiz=mk(m.Quiz,course_space=course,title="Sweep Quiz")
        question=mk(m.QuizQuestion,quiz=quiz,question_text="2+2?",options=["3","4"],correct_option=1,order=1)
        attempt=mk(m.QuizAttempt,quiz=quiz,student=self.student,answers={str(question.pk):1},score=1,total=1,percentage=Decimal("100.00"))
        vehicle=mk(m.Vehicle,registration="SWEEP-1",vehicle_type="bus",capacity=40)
        route=mk(m.TransportRoute,name="Sweep Route")
        stop=mk(m.RouteStop,route=route,name="Sweep Stop",order=1)
        allocation=mk(m.TransportAllocation,student=self.student,route=route,vehicle=vehicle,stop_name="Sweep Stop")
        lib_item=mk(m.LibraryItem,title="Sweep Book",total_copies=2)
        loan=mk(m.Loan,item=lib_item,student=self.student,issue_date=today,due_date=today+timezone.timedelta(days=7))
        inv_item=mk(m.InventoryItem,name="Sweep Item",low_stock_threshold=5)
        movement=mk(m.StockMovement,item=inv_item,movement_type="in",quantity=3,reason="Sweep")
        hostel=mk(m.Hostel,name="Sweep Hostel",gender="mixed")
        hostel_room=mk(m.HostelRoom,hostel=hostel,room_number="1",capacity=2)
        room_alloc=mk(m.RoomAllocation,room=hostel_room,student=self.student,check_in=today)
        cert_tmpl=mk(m.CertificateTemplate,name="Sweep Certificate",cert_type="merit")
        cert=mk(m.IssuedCertificate,template=cert_tmpl,student=self.student)
        ai_log=mk(m.AIQueryLog,user=self.owner_a,role="admin",question="attendance?",intent="attendance_summary",status="answered",sources=["AttendanceRecord"],response_summary="ok")
        config=mk(m.IntegrationConfig,channel="email",provider_name="Sweep Stub",is_enabled=False,config={"api_key":"sweep-secret"})
        outbound=mk(m.OutboundMessage,channel="email",recipient="guardian@example.com",template="fee_reminder",subject="Fee",body="Body",student=self.student)
        event=mk(m.Event,title="Sweep Event",starts_at=now+timezone.timedelta(days=1),ends_at=now+timezone.timedelta(days=1,hours=1),attendees="Staff")
        qr=mk(m.QRAttendanceSession,section=self.sec,date=today,token="sweep-token-a",created_by=self.owner_a)
        self.cases=[
            ("campuses",self.campus),("academic-years",self.year),("grades",self.grade),("sections",self.sec),
            ("subjects",self.subj),("staff",self.staff),("students",self.student),("guardians",self.guardian),
            ("guardian-links",link),("admissions",admission),("attendance-sessions",att_sess),("attendance-records",att_rec),
            ("fee-structures",fee_struct),("fee-items",fee_item),("invoices",invoice),("invoice-lines",inv_line),
            ("payments",payment),("receipts",payment.receipt),("announcements",announcement),("audit-events",audit),
            ("rooms",room),("teacher-availability",avail),("timetable-slots",slot),("salary-components",comp),
            ("staff-salaries",salary),("payroll-periods",period),("payslips",payslip),("grade-scales",scale),
            ("grade-bands",band),("exams",exam),("exam-subjects",exam_subj),("marks",mark),("results",result),
            ("course-spaces",course),("modules",module),("lessons",lesson),("assignments",assignment),
            ("submissions",submission),("quizzes",quiz),("quiz-questions",question),("quiz-attempts",attempt),
            ("vehicles",vehicle),("routes",route),("route-stops",stop),("transport-allocations",allocation),
            ("library-items",lib_item),("loans",loan),("inventory-items",inv_item),("stock-movements",movement),
            ("hostels",hostel),("hostel-rooms",hostel_room),("room-allocations",room_alloc),("certificate-templates",cert_tmpl),
            ("certificates",cert),("integrations/configs",config),("integrations/messages",outbound),
            ("events",event),("qr-attendance-sessions",qr),
        ]
        self.c=APIClient()
    def test_no_tenant_a_record_leaks_to_tenant_b(self):
        assert len(self.cases)==58, len(self.cases)
        self.c.force_authenticate(self.owner_b)
        for path,obj in self.cases:
            r=self.c.get(f"/api/v1/{path}/")
            assert r.status_code==200, (path,r.status_code)
            ids=[x["id"] for x in r.data.get("results",[])]
            assert obj.pk not in ids, (path,"leaked in list",obj.pk)
            assert "sweep-secret" not in str(r.data), (path,"secret leaked")
            d=self.c.get(f"/api/v1/{path}/{obj.pk}/")
            assert d.status_code==404, (path,"detail status",d.status_code)

class SecurityHardeningTests(TestCase):
    def setUp(self):
        self.plan=m.Plan.objects.create(name="SECPlan",max_students=100,max_staff=50)
        self.t1=m.Tenant.objects.create(name="Security One",slug="sec-one",plan=self.plan,subscription_status="active")
        self.user=User.objects.create_user("sec_owner",password="Strong@12345"); m.Membership.objects.create(user=self.user,tenant=self.t1,role="admin")
        self.c=APIClient()
    def test_login_throttle_after_five_failures(self):
        for i in range(5):
            r=self.c.post("/api/v1/auth/login/",{"username":"sec_owner","password":"WrongPass@999"},format="json")
            assert r.status_code==401, (i,r.status_code)
        r6=self.c.post("/api/v1/auth/login/",{"username":"sec_owner","password":"WrongPass@999"},format="json")
        assert r6.status_code==429, r6.status_code
    def test_security_headers_on_dashboard(self):
        # Anonymous root is the public landing page now (client testing
        # phase); headers checked there + login page + authed dashboard
        r0=self.client.get("/")
        assert r0.status_code==200 and "EduCore AI" in r0.content.decode(), r0.status_code
        assert r0.headers.get("X-Content-Type-Options")=="nosniff", r0.headers
        assert self.client.login(username="sec_owner",password="Strong@12345")
        r=self.client.get("/",follow=True)
        assert r.status_code==200
        assert r.headers.get("X-Content-Type-Options")=="nosniff", r.headers
        assert r.headers.get("X-Frame-Options")=="DENY", r.headers
        assert r.headers.get("Referrer-Policy")=="same-origin", r.headers
        rl=self.client.get("/login/")
        assert rl.headers.get("X-Content-Type-Options")=="nosniff", rl.headers
        assert rl.headers.get("X-Frame-Options")=="DENY", rl.headers
    def test_csrf_enforced_for_session_authenticated_post(self):
        from django.test import Client
        c=Client(enforce_csrf_checks=True)
        assert c.login(username="sec_owner",password="Strong@12345")
        r=c.post("/api/v1/students/",data='{"admission_no":"CSRF-1","full_name":"Blocked"}',content_type="application/json")
        assert r.status_code==403, r.status_code
        assert m.Student.objects.filter(tenant=self.t1,admission_no="CSRF-1").count()==0

# --- Fix round (10 Dec 2026): web login-first flow, dashboard design, web-login throttle ---
from django.core.cache import cache as _cache
from django.conf import settings as _settings

class WebAuthTests(TestCase):
    def setUp(self):
        _cache.clear()
        self.plan=m.Plan.objects.create(name="WebPlan",max_students=100,max_staff=50)
        self.t1=m.Tenant.objects.create(name="Web School",slug="web-school",plan=self.plan,subscription_status="active")
        self.owner=User.objects.create_user("web_owner",password="<redacted>")
        m.Membership.objects.create(user=self.owner,tenant=self.t1,role="admin")
    def test_anonymous_root_shows_landing(self):
        # Client testing phase: guest root = public landing with demo roles
        r=self.client.get("/")
        assert r.status_code==200, r.status_code
        assert "Try the Live Demo" in r.content.decode()
    def test_login_page_get_200(self):
        r=self.client.get("/login/")
        assert r.status_code==200, r.status_code
        body=r.content.decode()
        assert "EduCore AI" in body and 'name="password"' in body and 'name="username"' in body
        # Real credentials never show; demo password is shown on purpose
        # during the client testing phase (Ali's order, 28 Dec 2026)
        assert "WebPass@12345" not in body and "Demo@12345" in body
    def test_wrong_password_generic_error_no_session(self):
        r=self.client.post("/login/",{"username":"web_owner","password":"WrongPass@999"})
        assert r.status_code==200, r.status_code
        assert "Invalid username or password." in r.content.decode()
        # No session: root stays the public landing, no portal redirect
        r2=self.client.get("/")
        assert r2.status_code==200 and "Try the Live Demo" in r2.content.decode()
        # Unknown user gets the SAME generic error (no enumeration)
        r3=self.client.post("/login/",{"username":"no_such_user","password":"WrongPass@999"})
        assert "Invalid username or password." in r3.content.decode()
    def test_correct_login_dashboard_design_and_user(self):
        r=self.client.post("/login/",{"username":"web_owner","password":"<redacted>"})
        assert r.status_code==302 and r.headers.get("Location")=="/", (r.status_code, r.headers.get("Location"))
        r2=self.client.get("/",follow=True)
        assert r2.status_code==200, r2.status_code
        body=r2.content.decode()
        # Owner lands in his own Owner portal (fix round, 27 Dec 2026)
        for marker in ["sidebar","Logout","WebPlan","Web School","web_owner","Admin Portal","AI Assistant","Fee Collection Summary"]:
            assert marker in body, marker
        # No backend/API details may show in the UI (Ali's rule)
        assert "/api/v1/" not in body and "stub" not in body.lower()
    def test_logout_redirects_to_login_and_locks_dashboard(self):
        assert self.client.login(username="web_owner",password="<redacted>")
        assert self.client.get("/",follow=True).status_code==200
        r=self.client.post("/logout/")
        assert r.status_code==302 and r.headers.get("Location","").startswith("/login/"), r.status_code
        # Logged out: root is the public landing again, portal stays locked
        assert self.client.get("/").status_code==200
        assert self.client.get("/portal/admin/dashboard/").status_code==302
    def test_web_login_throttle_locks_after_five_failures(self):
        # No hard lock anymore: after repeated failures a math CAPTCHA is
        # required, and the correct password + CAPTCHA still gets in.
        from unittest.mock import patch
        with patch("core.views._time.sleep"):
            for i in range(5):
                r=self.client.post("/login/",{"username":"web_owner","password":"WrongPass@999"})
                assert r.status_code==200, (i, r.status_code)
            assert "Quick check" in r.content.decode()
            r6=self.client.post("/login/",{"username":"web_owner","password":"<redacted>"})
            assert r6.status_code==200 and self.client.get("/").status_code==200
            answer=self.client.session["captcha_a"]+self.client.session["captcha_b"]
            r7=self.client.post("/login/",{"username":"web_owner","password":"<redacted>","captcha_answer":str(answer)})
            assert r7.status_code==302, r7.status_code
    def test_anonymous_api_endpoints_still_blocked(self):
        for path in ["/api/v1/students/","/api/v1/payslips/","/api/v1/certificates/","/api/v1/integrations/configs/"]:
            r=self.client.get(path)
            assert r.status_code in (401,403), (path, r.status_code)
    def test_session_cookie_flags(self):
        assert _settings.SESSION_COOKIE_HTTPONLY is True
        assert _settings.SESSION_COOKIE_SAMESITE=="Lax"
        assert _settings.CSRF_COOKIE_SAMESITE=="Lax"
    def test_seed_demo_admin_is_staff_superuser_and_legacy_logins_gone(self):
        from django.core.management import call_command
        call_command("seed_demo")
        u=User.objects.get(username="demo_admin")
        assert u.is_staff and u.is_superuser
        for name in ["demo_teacher","demo_accountant","demo_student"]:
            assert not User.objects.get(username=name).is_staff, name
        # Owner/Principal/Director demo logins khatam (Ali, 27 Dec 2026)
        for name in ["demo_owner","demo_principal","demo_director"]:
            assert not User.objects.filter(username=name,is_active=True).exists(), name

# --- Redesign (13 Dec 2026): role portals + Super Head visibility matrix ---
class PortalTests(TestCase):
    def setUp(self):
        _cache.clear()
        from django.core.management import call_command
        call_command("seed_demo")
        self.c=APIClient()
    def _login(self,username):
        self.client.logout()
        assert self.client.login(username=username,password="Demo@12345"), username
    def test_each_role_lands_on_own_portal(self):
        expected={"demo_superhead":"/portal/super-head/dashboard/",
                  "demo_admin":"/portal/admin/dashboard/","demo_accountant":"/portal/accountant/dashboard/",
                  "demo_teacher":"/portal/teacher/dashboard/","demo_student":"/portal/student/dashboard/",
                  "demo_guardian":"/portal/guardian/dashboard/"}
        for username,home in expected.items():
            self._login(username)
            r=self.client.get("/")
            assert r.status_code==302 and r.headers.get("Location")==home,(username,r.headers.get("Location"))
            r2=self.client.get(home)
            assert r2.status_code==200,(username,r2.status_code)
            body=r2.content.decode()
            assert "/api/v1/" not in body and "stub" not in body.lower(),username
    def test_accountant_cannot_open_results_page_or_api(self):
        self._login("demo_accountant")
        assert self.client.get("/portal/accountant/dashboard/").status_code==200
        assert self.client.get("/portal/admin/exams/").status_code==403
        self.c.force_authenticate(User.objects.get(username="demo_accountant"))
        assert self.c.get("/api/v1/results/").status_code==403
        assert self.c.get("/api/v1/marks/").status_code==403
        assert self.c.get("/api/v1/invoices/").status_code==200
    def test_student_cannot_open_payroll_or_other_portals(self):
        self._login("demo_student")
        assert self.client.get("/portal/student/dashboard/").status_code==200
        assert self.client.get("/portal/accountant/payroll/").status_code==403
        assert self.client.get("/portal/teacher/dashboard/").status_code==403
        assert self.client.get("/portal/super-head/visibility/").status_code==403
        self.c.force_authenticate(User.objects.get(username="demo_student"))
        assert self.c.get("/api/v1/payslips/").status_code==403
        r=self.c.get("/api/v1/results/")
        assert r.status_code==200 and r.data["count"]==1, r.data  # own published result only
        r2=self.c.get("/api/v1/students/")
        assert r2.data["count"]==1 and r2.data["results"][0]["full_name"]=="Ali Raza", r2.data
    def test_teacher_sees_only_own_class_data(self):
        self._login("demo_teacher")
        r=self.client.get("/portal/teacher/classes/")
        assert r.status_code==200 and b"Grade 9 A" in r.content
        self.c.force_authenticate(User.objects.get(username="demo_teacher"))
        r2=self.c.get("/api/v1/students/")
        assert r2.data["count"]==10, r2.data  # Grade 9 A is her class
        assert self.c.get("/api/v1/invoices/").status_code==403  # fees not visible to teacher
    def test_guardian_sees_only_own_child(self):
        self._login("demo_guardian")
        r=self.client.get("/portal/guardian/dashboard/")
        assert r.status_code==200 and b"Ali Raza" in r.content and b"Hassan Javed" not in r.content
        self.c.force_authenticate(User.objects.get(username="demo_guardian"))
        r2=self.c.get("/api/v1/results/")
        assert r2.data["count"]==1, r2.data
        assert self.c.get("/api/v1/course-spaces/").status_code==403  # LMS not visible to guardian
    def test_super_head_matrix_change_takes_effect(self):
        # Default: accountant cannot see exams. Super Head grants view -> menu/page/API open.
        self._login("demo_superhead")
        r=self.client.get("/portal/super-head/visibility/")
        assert r.status_code==200 and b"Visibility" in r.content
        from .visibility import EDITABLE_ROLES, MODULE_KEYS, DEFAULT_MATRIX
        data={}
        for role in EDITABLE_ROLES:
            for module in MODULE_KEYS:
                data[f"level_{role}_{module}"]=DEFAULT_MATRIX[role][module]
        data["level_accountant_exams"]="view"
        r2=self.client.post("/portal/super-head/visibility/",data)
        assert r2.status_code==302, r2.status_code
        assert m.RoleVisibility.objects.filter(role="accountant",module="exams",level="view").exists()
        self.c.force_authenticate(User.objects.get(username="demo_accountant"))
        assert self.c.get("/api/v1/results/").status_code==200
        # Revoke again -> denied again
        self._login("demo_superhead")
        data["level_accountant_exams"]="none"
        self.client.post("/portal/super-head/visibility/",data)
        self.c.force_authenticate(User.objects.get(username="demo_accountant"))
        assert self.c.get("/api/v1/results/").status_code==403
    def test_teacher_can_mark_attendance_and_enter_marks_via_portal(self):
        self._login("demo_teacher")
        sec=m.Section.objects.get(tenant__slug="demo-school-lahore",name="A")
        stu=m.Student.objects.get(tenant__slug="demo-school-lahore",admission_no="DS-001")
        r=self.client.post("/portal/teacher/attendance/",{"section":sec.pk,"date":str(timezone.localdate()),f"status_{stu.pk}":"late"})
        assert r.status_code==302, r.status_code
        rec=m.AttendanceRecord.objects.get(session__section=sec,session__date=timezone.localdate(),student=stu)
        assert rec.status=="late", rec.status
        es=m.ExamSubject.objects.filter(tenant__slug="demo-school-lahore",subject__code="MATH").first()
        r2=self.client.post("/portal/teacher/marks/",{"exam_subject":es.pk,f"marks_{stu.pk}":"90"})
        assert r2.status_code==302, r2.status_code
        assert m.Mark.objects.get(exam_subject=es,student=stu).marks_obtained==Decimal("90")
    def test_student_lms_submit_and_quiz_via_portal(self):
        self._login("demo_student")
        r=self.client.get("/portal/student/lms/")
        assert r.status_code==200 and b"Science" in r.content and b"/api/v1/" not in r.content
        course=m.CourseSpace.objects.get(tenant__slug="demo-school-lahore",title__startswith="Science")
        r2=self.client.get(f"/portal/student/lms/course/{course.pk}/")
        assert r2.status_code==200 and b"Photosynthesis" in r2.content

# --- Fix round (27 Dec 2026): QA defects from 25-26 Dec live testing ---
class FixRoundTests(TestCase):
    def setUp(self):
        _cache.clear()
        from django.core.management import call_command
        call_command("seed_demo")
        self.c=APIClient()
        self.t=m.Tenant.objects.get(slug="demo-school-lahore")
    def _login(self,username):
        self.client.logout()
        assert self.client.login(username=username,password="Demo@12345"), username

    def test_admin_portal_legacy_redirects_and_no_menu_leak(self):
        self._login("demo_admin")
        r=self.client.get("/portal/admin/dashboard/")
        assert r.status_code==200 and b"Admin Portal" in r.content
        assert self.client.get("/portal/admin/admissions/").status_code==200
        # Purane Owner/Principal/Director links Admin portal par redirect hote hain
        for legacy in ["/portal/owner/dashboard/","/portal/principal/dashboard/","/portal/director/dashboard/"]:
            r=self.client.get(legacy)
            assert r.status_code==302 and r.headers.get("Location")=="/portal/admin/dashboard/",(legacy,r.status_code)
        r=self.client.get("/portal/director/results/")
        assert r.status_code==302 and r.headers.get("Location")=="/portal/admin/exams/"
        # Accountant opening teacher portal: blocked, teacher menu must not leak
        self._login("demo_accountant")
        r=self.client.get("/portal/teacher/dashboard/")
        assert r.status_code==403
        body=r.content.decode()
        assert "Mark Attendance" not in body and "My Classes" not in body, body[:500]
        assert "Accountant Portal" in body

    def test_admin_can_approve_admission_and_sees_student_attendance_list(self):
        self._login("demo_admin")
        r=self.client.get("/portal/admin/admissions/")
        assert r.status_code==200 and b"Approve" in r.content
        app=m.AdmissionApplication.objects.filter(tenant=self.t,status="pending").first()
        r2=self.client.post("/portal/admin/admissions/",{"application":app.pk,"action":"approve"})
        assert r2.status_code==302
        app.refresh_from_db(); assert app.status=="approved"
        r3=self.client.get("/portal/admin/attendance/")
        assert r3.status_code==200 and b"Ali Raza" in r3.content and b"Students" in r3.content

    def test_grade_pass_alignment_no_f_passed(self):
        bands={b.grade:(b.min_percent,b.max_percent) for b in m.GradeBand.objects.filter(tenant=self.t)}
        assert bands["F"][1]==Decimal("40") and bands["D"][0]==Decimal("40"), bands
        for res in m.StudentResult.objects.filter(tenant=self.t):
            assert not (res.passed and res.overall_grade=="F"), (res.student.full_name,res.percentage,res.overall_grade)
        omar=m.StudentResult.objects.get(tenant=self.t,student__full_name="Omar Farooq")
        assert omar.passed and omar.overall_grade=="D", (omar.percentage,omar.overall_grade)

    def test_seed_kpi_pattern_consistent(self):
        from .views import _fee_data
        fees=_fee_data(self.t)
        # 6x17000 paid + 2x10000 part = 122000; balance 2x7000 overdue + 2x17000 current
        assert fees["collected"]=="122000.00" and fees["balance_due"]=="48000.00", fees
        assert fees["overdue_balance"]=="14000.00" and fees["overdue_invoices"]==2, fees
        assert m.Staff.objects.filter(tenant=self.t).count()==5
        assert not m.Staff.objects.filter(tenant=self.t,phone="").exists()
        aslam=m.Staff.objects.get(tenant=self.t,full_name="Muhammad Aslam")
        assert aslam.email=="admin@demo.local" and aslam.role_type=="admin"
        # re-seed is idempotent for invoices/staff
        from django.core.management import call_command
        call_command("seed_demo")
        assert m.Invoice.objects.filter(tenant=self.t).count()==10
        assert _fee_data(self.t)["overdue_balance"]=="14000.00"
        # timetable differs across weekdays
        mon=[s.subject.code for s in m.TimetableSlot.objects.filter(tenant=self.t,weekday=0).order_by("period_number")]
        tue=[s.subject.code for s in m.TimetableSlot.objects.filter(tenant=self.t,weekday=1).order_by("period_number")]
        assert mon!=tue, (mon,tue)
        # library overdue fine accrued > 0
        loan=m.Loan.objects.get(tenant=self.t,item__title="Urdu Adab")
        assert loan.is_overdue and loan.fine_due==Decimal("60.00"), loan.fine_due

    def test_ai_at_risk_names_and_attendance_counts(self):
        self.c.force_authenticate(User.objects.get(username="demo_admin"))
        r=self.c.post("/api/v1/ai/ask/",{"question":"Which students are at risk?"},format="json")
        assert r.status_code==200, r.data
        answer=r.data["answer"]
        assert "Noor Fatima" in answer and "Omar Farooq" in answer, answer
        assert "Overdue fees" in answer or "needs support" in answer, answer
        r2=self.c.post("/api/v1/ai/ask/",{"question":"How can I improve attendance?"},format="json")
        d=r2.data["data"]
        assert d["present"]+d["late"]+d["absent"]+d["leave"]==d["records"], d
        assert "follow up" in r2.data["answer"].lower(), r2.data["answer"]

    def test_student_ai_presets_exclude_at_risk_and_hostel_own_only(self):
        self._login("demo_student")
        r=self.client.get("/portal/student/ai/")
        assert r.status_code==200 and b"Which students are at risk?" not in r.content
        r2=self.client.get("/portal/student/hostel/")
        assert r2.status_code==200 and b"Boys Hostel A" in r2.content
        assert b"Route 1" in r2.content  # own route only (he is allocated to it)

    def test_login_no_store_and_friendly_csrf_and_404(self):
        r=self.client.get("/login/")
        assert "no-store" in r.headers.get("Cache-Control",""), r.headers.get("Cache-Control")
        from django.test import Client, override_settings
        c=Client(enforce_csrf_checks=True)
        r2=c.post("/login/",{"username":"demo_admin","password":"Demo@12345"})
        assert r2.status_code==403 and b"Sign In Again" in r2.content, r2.status_code
        assert b"CSRF verification failed" not in r2.content
        self._login("demo_accountant")
        with override_settings(DEBUG=False):
            r3=self.client.get("/portal/accountant/results/")
            assert r3.status_code==404 and b"Page not found" in r3.content, r3.status_code
            assert b"Go to My Dashboard" in r3.content
        assert _settings.SESSION_COOKIE_AGE==8*60*60
        assert _settings.CSRF_FAILURE_VIEW=="core.views.csrf_failure"

    def test_announcements_audience_label_and_no_skeleton(self):
        self._login("demo_superhead")
        r=self.client.get("/portal/super-head/announcements/")
        body=r.content.decode()
        assert "Pilotall" not in body and "Everyone" in body, body[:800]
        assert "skeleton" not in body.lower()

class PrintableDocumentTests(TestCase):
    def setUp(self):
        _cache.clear()
        from django.core.management import call_command
        call_command("seed_demo")
        self.t=m.Tenant.objects.get(slug="demo-school-lahore")
        self.student=m.Student.objects.get(tenant=self.t,admission_no="DS-001")  # Ali Raza, demo_student
    def _login(self,username):
        self.client.logout()
        assert self.client.login(username=username,password="Demo@12345"), username

    def test_student_prints_own_certificate_report_card_and_receipt(self):
        self._login("demo_student")
        cert=m.IssuedCertificate.objects.filter(tenant=self.t,student=self.student).first()
        r=self.client.get(f"/portal/student/certificates/{cert.pk}/print/")
        assert r.status_code==200 and b"Certificate of Appreciation" in r.content, r.status_code
        assert b"Ali Raza" in r.content and b"Head of Institute" in r.content and b"@media print" in r.content
        r2=self.client.get(f"/portal/student/results/{self.student.pk}/report-card/")
        assert r2.status_code==200 and b"Report Card" in r2.content and b"Promoted" in r2.content, r2.status_code
        assert b"Mathematics" in r2.content and b"Class In-charge" in r2.content
        payment=m.Payment.objects.filter(tenant=self.t,invoice__student=self.student).first()
        r3=self.client.get(f"/portal/student/payments/{payment.pk}/receipt/")
        assert r3.status_code==200 and b"Parent Copy" in r3.content, r3.status_code
        assert b"Seventeen Thousand Rupees Only" in r3.content and b"computer generated receipt" in r3.content
        # list pages link to the documents
        assert b"Print Certificate" in self.client.get("/portal/student/certificates/").content
        assert b"Print Report Card" in self.client.get("/portal/student/results/").content
        assert b"/receipt/" in self.client.get("/portal/student/fees/").content

    def test_documents_scoped_to_own_student(self):
        other=m.Student.objects.get(tenant=self.t,admission_no="DS-005")
        self._login("demo_student")
        assert self.client.get(f"/portal/student/results/{other.pk}/report-card/").status_code==403
        other_payment=m.Payment.objects.filter(tenant=self.t,invoice__student=other).first()
        assert self.client.get(f"/portal/student/payments/{other_payment.pk}/receipt/").status_code==403
        # accountant + guardian + teacher routes work for their scope
        self._login("demo_accountant")
        payment=m.Payment.objects.filter(tenant=self.t,invoice__student=self.student).first()
        assert self.client.get(f"/portal/accountant/payments/{payment.pk}/receipt/").status_code==200
        self._login("demo_guardian")
        assert self.client.get(f"/portal/guardian/results/{self.student.pk}/report-card/").status_code==200
        self._login("demo_teacher")
        assert self.client.get(f"/portal/teacher/results/{self.student.pk}/report-card/").status_code==200

    def test_amount_in_words(self):
        from .portal_views import _amount_in_words
        assert _amount_in_words(Decimal("17000"))=="Seventeen Thousand Rupees Only"
        assert _amount_in_words(Decimal("122000"))=="One Lakh Twenty Two Thousand Rupees Only"
        assert _amount_in_words(Decimal("0"))=="Zero Rupees Only"

class LoginProtectionTests(TestCase):
    def setUp(self):
        _cache.clear()
        self.plan=m.Plan.objects.create(name="LoginPlan",max_students=100,max_staff=50)
        self.t1=m.Tenant.objects.create(name="Login School",slug="login-school",plan=self.plan,subscription_status="active")
        self.user=User.objects.create_user("login_user",password="LoginPass@12345")
        m.Membership.objects.create(user=self.user,tenant=self.t1,role="admin")

    def test_delay_and_captcha_trigger_and_reset_on_success(self):
        from unittest.mock import patch
        from .views import _login_delay_seconds, _recent_login_fails
        assert [_login_delay_seconds(n) for n in (0,2,3,4,5,20)]==[0,0,1,2,4,16]
        with patch("core.views._time.sleep") as sleep_mock:
            for i in range(3):
                r=self.client.post("/login/",{"username":"login_user","password":"WrongPass@999"})
                assert r.status_code==200
            assert _recent_login_fails("login_user")==3
            assert m.LoginAttempt.objects.filter(username="login_user",success=False).count()==3
            assert m.AuditEvent.objects.filter(action="auth.login_failed").count()==3
            # 4th attempt is delayed and needs CAPTCHA
            r=self.client.post("/login/",{"username":"login_user","password":"LoginPass@12345"})
            assert r.status_code==200 and "Quick check" in r.content.decode()
            assert sleep_mock.called
            answer=self.client.session["captcha_a"]+self.client.session["captcha_b"]
            r2=self.client.post("/login/",{"username":"login_user","password":"LoginPass@12345","captcha_answer":str(answer)})
            assert r2.status_code==302, r2.status_code
            # success resets the account count
            assert _recent_login_fails("login_user")==0
            assert m.AuditEvent.objects.filter(action="auth.login_success").count()==1

    def test_failed_login_visible_in_super_head_audit(self):
        from django.core.management import call_command
        call_command("seed_demo")
        self.client.post("/login/",{"username":"demo_admin","password":"WrongPass@999"})
        assert self.client.login(username="demo_superhead",password="Demo@12345")
        r=self.client.get("/portal/super-head/audit/")
        assert r.status_code==200 and b"auth.login_failed" in r.content

# --- CRUD round (27 Dec 2026): Add/Edit/Remove/Undo per role x module ---
class CrudTests(TestCase):
    def setUp(self):
        _cache.clear()
        from django.core.management import call_command
        call_command("seed_demo")
        self.t = m.Tenant.objects.get(slug="demo-school") if m.Tenant.objects.filter(slug="demo-school").exists() else m.Tenant.objects.first()
    def _login(self, username):
        self.client.logout()
        assert self.client.login(username=username, password="Demo@12345"), username
    def test_admin_add_edit_delete_undo_staff(self):
        self._login("demo_admin")
        r = self.client.get("/portal/admin/staff/")
        assert b"Add Teacher / Staff" in r.content
        r = self.client.post("/portal/admin/manage/staff/add/", {
            "full_name": "TEST Teacher", "role_type": "teacher", "email": "test.teacher@demo.local",
            "phone": "0300-0000000", "department": "Science", "subject": "Physics", "salary": "75000"})
        assert r.status_code == 302, r.status_code
        staff = m.Staff.objects.get(tenant=self.t, full_name="TEST Teacher")
        assert staff.department == "Science" and staff.subject == "Physics"
        assert m.StaffSalary.objects.get(tenant=self.t, staff=staff).basic_salary == Decimal("75000")
        assert m.AuditEvent.objects.filter(tenant=self.t, action="staff.create").exists()
        # edit
        r = self.client.post(f"/portal/admin/manage/staff/{staff.pk}/edit/", {
            "full_name": "TEST Teacher Edited", "role_type": "teacher", "email": "", "phone": "",
            "department": "Maths", "subject": "Algebra", "salary": "80000"})
        assert r.status_code == 302
        staff.refresh_from_db()
        assert staff.full_name == "TEST Teacher Edited" and staff.department == "Maths"
        # remove (soft) + undo banner + restore
        r = self.client.post(f"/portal/admin/manage/staff/{staff.pk}/delete/", follow=True)
        assert b"Undo" in r.content
        staff.refresh_from_db(); assert staff.is_deleted
        assert b"TEST Teacher Edited" not in self.client.get("/portal/admin/staff/").content
        r = self.client.post(f"/portal/admin/manage/staff/{staff.pk}/undo/")
        assert r.status_code == 302
        staff.refresh_from_db(); assert not staff.is_deleted
        assert m.AuditEvent.objects.filter(tenant=self.t, action="staff.restore").exists()
    def test_admin_add_student_with_guardian(self):
        self._login("demo_admin")
        grade = m.GradeLevel.objects.filter(tenant=self.t).first()
        section = m.Section.objects.filter(tenant=self.t, grade=grade).first()
        r = self.client.post("/portal/admin/manage/student/add/", {
            "full_name": "TEST Student", "admission_no": "TEST-001", "grade": grade.pk,
            "section": section.pk if section else "", "status": "active", "date_of_birth": "",
            "guardian_name": "TEST Guardian", "guardian_phone": "0300-1111111"})
        assert r.status_code == 302, r.content[:500]
        stu = m.Student.objects.get(tenant=self.t, admission_no="TEST-001")
        assert m.GuardianStudentLink.objects.filter(tenant=self.t, student=stu,
                                                   guardian__full_name="TEST Guardian").exists()
    def test_view_role_cannot_post_or_see_buttons(self):
        # Teacher has students=view: no staff edit, direct POST blocked.
        self._login("demo_teacher")
        r = self.client.post("/portal/teacher/manage/staff/add/", {
            "full_name": "TEST Blocked", "role_type": "teacher"})
        assert r.status_code == 403, r.status_code
        assert not m.Staff.objects.filter(tenant=self.t, full_name="TEST Blocked").exists()
        # Accountant announcements=view: compose/edit blocked.
        self._login("demo_accountant")
        ann = m.Announcement.objects.filter(tenant=self.t).first()
        r = self.client.post(f"/portal/accountant/manage/announcement/{ann.pk}/delete/")
        assert r.status_code == 403
        ann.refresh_from_db(); assert not ann.is_deleted
    def test_student_and_guardian_have_no_edit_routes(self):
        self._login("demo_student")
        for url in ["/portal/student/manage/staff/add/", "/portal/student/manage/assignment/add/",
                    "/portal/student/manage/announcement/add/"]:
            r = self.client.post(url, {"full_name": "TEST X", "title": "TEST X"})
            assert r.status_code == 403, (url, r.status_code)
        r = self.client.get("/portal/student/lms/")
        assert b"Add Course" not in r.content
        self._login("demo_guardian")
        r = self.client.post("/portal/guardian/manage/student/add/", {"full_name": "TEST X", "admission_no": "TEST-9"})
        assert r.status_code == 403
    def test_tenant_isolation_edit_delete_404(self):
        other = m.Tenant.objects.create(name="TEST Other School", slug="test-other-school")
        foreign = m.Staff.objects.create(tenant=other, full_name="TEST Foreign Teacher", role_type="teacher")
        self._login("demo_admin")
        r = self.client.get(f"/portal/admin/manage/staff/{foreign.pk}/edit/")
        assert r.status_code == 404, r.status_code
        r = self.client.post(f"/portal/admin/manage/staff/{foreign.pk}/delete/")
        assert r.status_code == 404
        foreign.refresh_from_db(); assert not foreign.is_deleted
    def test_accountant_invoice_payment_reverse_undo(self):
        self._login("demo_accountant")
        stu = m.Student.objects.filter(tenant=self.t, status="active").first()
        today = timezone.localdate()
        r = self.client.post("/portal/accountant/manage/invoice/add/", {
            "student": stu.pk, "issue_date": str(today), "due_date": str(today),
            "line_description": "TEST Fee", "line_amount": "5000"})
        assert r.status_code == 302, r.content[:500]
        inv = m.Invoice.objects.filter(tenant=self.t, student=stu, lines__description="TEST Fee").first()
        assert inv is not None and inv.total == Decimal("5000")
        pay = m.Payment.objects.create(tenant=self.t, invoice=inv, amount=Decimal("5000"), method="cash")
        assert inv.balance == Decimal("0")
        r = self.client.post(f"/portal/accountant/manage/payment/{pay.pk}/delete/", follow=True)
        assert b"Undo" in r.content
        pay.refresh_from_db(); assert pay.is_reversed
        assert m.Invoice.objects.get(pk=inv.pk).balance == Decimal("5000")
        self.client.post(f"/portal/accountant/manage/payment/{pay.pk}/undo/")
        assert m.Invoice.objects.get(pk=inv.pk).balance == Decimal("0")
    def test_teacher_lms_own_course_only_and_admissions_undo(self):
        self._login("demo_teacher")
        r = self.client.get("/portal/teacher/assignments/")
        assert b"My Quizzes" in r.content and b"Create Quiz" in r.content
        # teacher cannot edit staff (students=view)
        staff = m.Staff.objects.filter(tenant=self.t).first()
        r = self.client.post(f"/portal/teacher/manage/staff/{staff.pk}/delete/")
        assert r.status_code == 403
        # admin: admission approve then undo decision
        self._login("demo_admin")
        app = m.AdmissionApplication.objects.filter(tenant=self.t, status="pending").first()
        if app is None:
            app = m.AdmissionApplication.objects.create(tenant=self.t, applicant_name="TEST Applicant")
        self.client.post("/portal/admin/admissions/", {"application": app.pk, "action": "approve"})
        app.refresh_from_db(); assert app.status == "approved"
        self.client.post(f"/portal/admin/manage/admission/{app.pk}/action/undo-decision/")
        app.refresh_from_db(); assert app.status == "pending"
    def test_super_head_institution_add_archive_undo(self):
        self._login("demo_superhead")
        r = self.client.get("/portal/super-head/institutions/")
        assert b"Add Institution" in r.content
        r = self.client.post("/portal/super-head/manage/institution/add/", {
            "name": "TEST New School", "slug": "", "plan": "", "subscription_status": "trial", "currency": "PKR"})
        assert r.status_code == 302, r.content[:500]
        inst = m.Tenant.objects.get(name="TEST New School")
        assert inst.slug == "test-new-school"
        self.client.post(f"/portal/super-head/manage/institution/{inst.pk}/delete/")
        inst.refresh_from_db(); assert inst.is_deleted
        self.client.post(f"/portal/super-head/manage/institution/{inst.pk}/undo/")
        inst.refresh_from_db(); assert not inst.is_deleted
    def test_all_role_pages_load_with_crud_buttons(self):
        from core import visibility as vis
        users = {"super-head": "demo_superhead", "admin": "demo_admin", "accountant": "demo_accountant",
                 "teacher": "demo_teacher", "student": "demo_student", "guardian": "demo_guardian"}
        for portal, username in users.items():
            self._login(username)
            for slug, _label, _mod, _mono in vis.PORTAL_PAGES[portal]:
                r = self.client.get(f"/portal/{portal}/{slug}/")
                assert r.status_code == 200, (portal, slug, r.status_code)
        # Admin sees the headline Add buttons Ali asked for.
        self._login("demo_admin")
        assert b"Add Teacher / Staff" in self.client.get("/portal/admin/staff/").content
        assert b"Add Student" in self.client.get("/portal/admin/students/").content
        assert b"Add Class" in self.client.get("/portal/admin/classes/").content
        assert b"Add Period" in self.client.get("/portal/admin/timetable/").content
        assert b"Create Exam" in self.client.get("/portal/admin/exams/").content
        assert b"Add Book" in self.client.get("/portal/admin/operations/").content
        assert b"Create Invoice" in self.client.get("/portal/admin/fees/").content
        # Accountant (fees full, students view) sees no Add Student button.
        self._login("demo_accountant")
        assert b"Add Student" not in self.client.get("/portal/accountant/students/").content
        assert b"Create Invoice" in self.client.get("/portal/accountant/invoices/").content

# --- Role merge + Subscriptions (Ali, 27 Dec 2026) ---
class RoleMergeSubscriptionTests(TestCase):
    def setUp(self):
        _cache.clear()
        from django.core.management import call_command
        call_command("seed_demo")
        self.t = m.Tenant.objects.get(slug="demo-school-lahore")
        self.t2 = m.Tenant.objects.get(slug="demo-academy-karachi")
    def _login(self, username):
        self.client.logout()
        assert self.client.login(username=username, password="Demo@12345"), username

    def test_director_role_and_portal_gone_admin_has_all_modules(self):
        from core import visibility as vis
        assert "director" not in dict(m.ROLES)
        assert "director" not in vis.DEFAULT_MATRIX and "director" not in vis.PORTAL_PAGES
        assert "owner" not in vis.PORTAL_PAGES and "principal" not in vis.PORTAL_PAGES
        # Admin: institution ke sab modules full (platform modules super head ke)
        for module in vis.MODULE_KEYS:
            expected = "none" if module in ("institutions", "visibility") else "full"
            assert vis.DEFAULT_MATRIX["admin"][module] == expected, module
        # demo logins: sirf naye walay
        for name in ["demo_superhead", "demo_admin", "demo_accountant",
                     "demo_teacher", "demo_student", "demo_guardian"]:
            assert User.objects.filter(username=name, is_active=True).exists(), name
        for name in ["demo_owner", "demo_principal", "demo_director"]:
            assert not User.objects.filter(username=name, is_active=True).exists(), name
        # staff records mein director/principal nahi
        assert not m.Staff.objects.filter(role_type__in=["director", "principal"]).exists()
        # admin sab pages khol sakta hai, fees/payroll/lms samet
        self._login("demo_admin")
        for slug in ["dashboard", "students", "staff", "classes", "admissions",
                     "attendance", "fees", "payroll", "timetable", "exams", "lms",
                     "operations", "certificates", "announcements", "ai", "audit"]:
            r = self.client.get(f"/portal/admin/{slug}/")
            assert r.status_code == 200, (slug, r.status_code)

    def test_subscription_status_math(self):
        from datetime import timedelta
        today = timezone.localdate()
        def sub(end):
            return m.Subscription(tenant=self.t, plan_name="Professional",
                                  start_date=end - timedelta(days=30), end_date=end,
                                  amount=Decimal("25000"))
        assert sub(today + timedelta(days=20)).status == "active"
        assert sub(today + timedelta(days=20)).days_remaining == 20
        assert sub(today + timedelta(days=7)).status == "expiring_soon"
        assert sub(today + timedelta(days=1)).status == "expiring_soon"
        assert sub(today).status == "expiring_soon"
        assert sub(today - timedelta(days=1)).status == "expired"
        # seed misaalein: school expiring soon, academy active
        school = m.Subscription.objects.get(tenant=self.t)
        academy = m.Subscription.objects.get(tenant=self.t2)
        assert school.status == "expiring_soon" and school.days_remaining == 1
        assert academy.status == "active"

    def test_auto_reminders_day_before_and_expiry_day_queued_honestly(self):
        from datetime import timedelta
        from django.test import override_settings
        from core.subscriptions import ensure_auto_reminders
        today = timezone.localdate()
        # seed school sub ends tomorrow -> aaj day-before reminder banna chahiye
        with override_settings(EMAIL_HOST=""):
            created = ensure_auto_reminders(today=today)
            kinds = {(r.tenant.slug, r.kind) for r in created}
            assert ("demo-school-lahore", "auto_day_before") in kinds, kinds
            reminder = m.SubscriptionReminder.objects.get(
                tenant=self.t, kind="auto_day_before")
            # email provider nahi -> queued, jhoota sent nahi
            assert reminder.status == "queued"
            assert "not configured" in reminder.provider_note
            assert "pay your dues" in reminder.body.lower()
            assert "Demo School Lahore" in reminder.body
            # dobara chalane par duplicate nahi
            assert ensure_auto_reminders(today=today) == []
            # expiry walay din doosra reminder
            created2 = ensure_auto_reminders(today=today + timedelta(days=1))
            assert any(r.kind == "auto_expiry_day" for r in created2)
        assert m.AuditEvent.objects.filter(tenant=self.t,
                                           action="subscription.reminder.auto_day_before").exists()

    def test_reminder_sends_only_when_email_configured(self):
        from django.test import override_settings
        from django.core import mail
        from core.subscriptions import create_reminder
        sub = m.Subscription.objects.get(tenant=self.t)
        with override_settings(EMAIL_HOST="smtp.example.com",
                               EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            reminder = create_reminder(sub, kind="manual")
            assert reminder.status == "sent" and reminder.sent_at is not None
            assert len(mail.outbox) == 1
            assert mail.outbox[0].to == [sub.contact_email]

    def test_super_head_subscription_page_edit_renew_send(self):
        from datetime import timedelta
        self._login("demo_superhead")
        r = self.client.get("/portal/super-head/subscriptions/")
        assert r.status_code == 200
        body = r.content.decode()
        assert "Demo School Lahore" in body and "Expiring Soon" in body
        assert "Demo Academy Karachi" in body and "Active" in body
        assert "Send Reminder" in body and "Queued" in body  # auto reminder queue mein
        assert "not" in body.lower() and "actually emailed" in body
        sub = m.Subscription.objects.get(tenant=self.t)
        # manual reminder -> queued (provider nahi), audit record
        r = self.client.post("/portal/super-head/subscriptions/",
                             {"action": "send-reminder", "subscription": sub.pk}, follow=True)
        assert b"QUEUED" in r.content
        assert m.SubscriptionReminder.objects.filter(tenant=self.t, kind="manual",
                                                     status="queued").exists()
        # renew: nayi end date
        new_end = timezone.localdate() + timedelta(days=40)
        r = self.client.post("/portal/super-head/subscriptions/",
                             {"action": "renew", "subscription": sub.pk,
                              "new_end_date": str(new_end)})
        assert r.status_code == 302
        sub.refresh_from_db()
        assert sub.end_date == new_end and sub.status == "active"
        assert m.AuditEvent.objects.filter(tenant=self.t, action="subscription.renew").exists()
        # dashboard par alert gaya (ab active hai)
        r = self.client.get("/portal/super-head/dashboard/")
        assert b"Subscription Alerts" not in r.content
        # admin subscriptions page nahi khol sakta
        self._login("demo_admin")
        assert self.client.get("/portal/admin/subscriptions/").status_code in (403, 404)
        assert self.client.get("/portal/super-head/subscriptions/").status_code == 403

    def test_expired_subscription_banner_for_admin_not_student(self):
        from datetime import timedelta
        sub = m.Subscription.objects.get(tenant=self.t)
        sub.end_date = timezone.localdate() - timedelta(days=2)
        sub.save(update_fields=["end_date"])
        assert sub.status == "expired"
        self._login("demo_admin")
        r = self.client.get("/portal/admin/dashboard/")
        assert b"subscription expired" in r.content.lower()
        assert b"pay your dues" in r.content.lower()
        # data band nahi: admin pages phir bhi khulte hain
        assert self.client.get("/portal/admin/students/").status_code == 200
        # student portal untouched: banner nahi
        self._login("demo_student")
        r = self.client.get("/portal/student/dashboard/")
        assert b"subscription expired" not in r.content.lower()
        # super head dashboard par expired alert
        self._login("demo_superhead")
        r = self.client.get("/portal/super-head/dashboard/")
        assert b"Subscription Alerts" in r.content and b"Expired" in r.content

    def test_subscription_visible_only_to_admin_and_super_head(self):
        # Expired subscription: warning sirf Admin ko, baqiyon ko kuch nahi.
        from datetime import timedelta
        sub = m.Subscription.objects.get(tenant=self.t)
        sub.end_date = timezone.localdate() - timedelta(days=2)
        sub.amount = Decimal("25000")
        sub.save(update_fields=["end_date", "amount"])
        # Admin: banner nazar aata hai
        self._login("demo_admin")
        r = self.client.get("/portal/admin/dashboard/")
        assert b"subscription expired" in r.content.lower()
        # Teacher / Accountant / Student / Guardian: na banner, na raqam, na menu
        for username, home in [("demo_teacher", "/portal/teacher/dashboard/"),
                               ("demo_accountant", "/portal/accountant/dashboard/"),
                               ("demo_student", "/portal/student/dashboard/"),
                               ("demo_guardian", "/portal/guardian/dashboard/")]:
            self._login(username)
            body = self.client.get(home).content.decode().lower()
            assert "subscription expired" not in body, username
            assert "subscriptions" not in body, username
            assert "pay your dues" not in body, username
            # direct URL se subscription page bhi band
            assert self.client.get("/portal/super-head/subscriptions/").status_code == 403, username
            portal = home.split("/")[2]
            assert self.client.get(f"/portal/{portal}/subscriptions/").status_code in (403, 404), username
        # Super Head: poora page khulta hai
        self._login("demo_superhead")
        r = self.client.get("/portal/super-head/subscriptions/")
        assert r.status_code == 200 and b"25,000" in r.content

class BootstrapTests(TestCase):
    """Neon shift: migrate hamesha, seed sirf khaali DB par ek dafa."""
    def _run(self, marker):
        from unittest.mock import patch
        from . import bootstrap
        with patch.object(bootstrap, "call_command") as mock_cmd:
            result = bootstrap.ensure_database(marker_path=marker)
        calls = [c.args[0] for c in mock_cmd.call_args_list]
        return result, calls

    def test_empty_db_migrates_and_seeds_once(self):
        import os, tempfile
        from django.contrib.auth.models import Group
        from .bootstrap import SENTINEL_GROUP
        marker = os.path.join(tempfile.mkdtemp(), "marker")
        # Khaali DB: migrate + seed, sentinel ban gaya
        result, calls = self._run(marker)
        assert calls == ["migrate", "seed_demo"], calls
        assert result["seeded"] is True
        assert Group.objects.filter(name=SENTINEL_GROUP).exists()
        # Nayi instance (marker nahi) lekin DB bhari hai: sirf migrate,
        # seed dobara nahi — permanent data reset nahi hoga
        os.remove(marker)
        result, calls = self._run(marker)
        assert calls == ["migrate"], calls
        assert result["seeded"] is False

    def test_existing_data_without_sentinel_is_not_reseeded(self):
        import os, tempfile
        plan = m.Plan.objects.create(name="P", max_students=10, max_staff=5)
        m.Tenant.objects.create(name="Asal School", slug="asal", plan=plan)
        User.objects.create_user("asal_admin", password="x" * 12)
        marker = os.path.join(tempfile.mkdtemp(), "marker")
        result, calls = self._run(marker)
        assert calls == ["migrate"], calls
        assert result["seeded"] is False

    def test_marker_skips_everything(self):
        import os, tempfile
        marker = os.path.join(tempfile.mkdtemp(), "marker")
        open(marker, "w").write("ok")
        result, calls = self._run(marker)
        assert calls == [] and result["skipped"] is True

    def test_failure_is_logged_raised_and_marker_not_written(self):
        # 27 Dec live 500: failure khamoshi se nigal liya gaya tha.
        # Ab asal wajah log ho, exception uthay, marker na bane.
        import contextlib, io, os, tempfile
        from unittest.mock import patch
        from . import bootstrap
        marker = os.path.join(tempfile.mkdtemp(), "marker")
        stderr = io.StringIO()
        with patch.object(bootstrap, "call_command",
                          side_effect=RuntimeError("boom-migrate")), \
                patch.object(bootstrap.time, "sleep", lambda s: None), \
                contextlib.redirect_stderr(stderr):
            with self.assertRaises(RuntimeError):
                bootstrap.ensure_database(marker_path=marker)
        assert not os.path.exists(marker)
        log = stderr.getvalue()
        assert "boom-migrate" in log and "FAILED" in log, log

    def test_middleware_retries_bootstrap_on_first_request(self):
        import os
        from unittest.mock import patch
        from django.test import RequestFactory
        from .middleware import BootstrapMiddleware
        BootstrapMiddleware._last_attempt = 0.0
        calls = []
        mw = BootstrapMiddleware(lambda request: "response")
        request = RequestFactory().get("/login/")
        with patch.dict(os.environ, {"EDUCORE_VERCEL": "1"}), \
                patch("core.bootstrap.ensure_database",
                      side_effect=lambda: calls.append(1)), \
                patch("core.bootstrap.MARKER_PATH", "/tmp/no-such-marker-xyz"):
            assert mw(request) == "response"
        assert calls == [1]
        # Marker maujood ho to bootstrap nahi chalta
        BootstrapMiddleware._last_attempt = 0.0
        with patch.dict(os.environ, {"EDUCORE_VERCEL": "1"}), \
                patch("core.bootstrap.ensure_database",
                      side_effect=lambda: calls.append(1)), \
                patch("core.bootstrap.MARKER_PATH", __file__):
            assert mw(request) == "response"
        assert calls == [1]

class LandingLoginTests(TestCase):
    """Client testing phase: public landing + demo-role login buttons."""
    def test_guest_root_sees_landing_with_demo_roles(self):
        r = self.client.get("/")
        assert r.status_code == 200, r.status_code
        body = r.content.decode()
        for text in ("EduCore AI", "one simple system", "Fees &amp; Receipts",
                     "Report Cards", "demo_admin", "demo_teacher",
                     "demo_student", "Demo@12345", "/login/?u=demo_admin"):
            assert text in body, text

    def test_login_page_demo_buttons_and_prefill(self):
        r = self.client.get("/login/")
        assert r.status_code == 200
        body = r.content.decode()
        for text in ("Tap a Role", "demo_accountant", "demo_guardian",
                     "demo_superhead", "Demo@12345", "Testing phase only"):
            assert text in body, text
        r2 = self.client.get("/login/?u=demo_teacher")
        assert 'value="demo_teacher"' in r2.content.decode()
        # Whitelist: arbitrary prefill kabhi nahi
        r3 = self.client.get("/login/?u=evil_user")
        assert 'value="evil_user"' not in r3.content.decode()

    def test_signed_in_root_still_redirects_to_portal(self):
        plan = m.Plan.objects.create(name="LandingPlan", max_students=10, max_staff=10)
        tenant = m.Tenant.objects.create(name="Landing School", slug="landing",
                                         plan=plan, subscription_status="active")
        user = User.objects.create_user("landing_admin", password="LandingPass123")
        m.Membership.objects.create(user=user, tenant=tenant, role="admin")
        self.client.force_login(user)
        r = self.client.get("/")
        assert r.status_code == 302, r.status_code
        assert "/portal/admin/" in r.url, r.url
