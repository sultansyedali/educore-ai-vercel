from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from django.utils import timezone
from decimal import Decimal
from core import models as m
PW="Demo@12345"
def user(username,email):
    u,_=User.objects.get_or_create(username=username,defaults={"email":email}); u.set_password(PW); u.save(); return u
def seed_staff(tenant,name,role_type,email,phone,user_obj=None):
    obj,_=m.Staff.objects.get_or_create(tenant=tenant,full_name=name,
        defaults={"role_type":role_type,"email":email,"phone":phone,"user":user_obj})
    changed=[]
    for field,value in [("role_type",role_type),("email",email),("phone",phone)]:
        if getattr(obj,field)!=value: setattr(obj,field,value); changed.append(field)
    if user_obj is not None and obj.user_id!=user_obj.id: obj.user=user_obj; changed.append("user")
    if changed: obj.save(update_fields=changed)
    return obj
class Command(BaseCommand):
    help="Seed two demo tenants (proves isolation) with demo data"
    def handle(self,*a,**k):
        plan,_=m.Plan.objects.get_or_create(name="Professional",defaults={"max_students":500,"max_staff":50,"price_monthly":Decimal("25000")})
        plan2,_=m.Plan.objects.get_or_create(name="Starter",defaults={"max_students":100,"max_staff":20,"price_monthly":Decimal("10000")})
        t,_=m.Tenant.objects.get_or_create(slug="demo-school-lahore",defaults={"name":"Demo School Lahore","plan":plan,"subscription_status":"active"})
        t2,_=m.Tenant.objects.get_or_create(slug="demo-academy-karachi",defaults={"name":"Demo Academy Karachi","plan":plan2,"subscription_status":"trial"})
        # Ali ka faisla (27 Dec 2026): Owner/Principal/Admin ek hi banda ->
        # ek hi demo_admin login. Director khatam. Super Head = Ali.
        users={r:user(f"demo_{r}",f"{r}@demo.local") for r in ["admin","teacher","accountant","student","superhead","guardian"]}
        # Purane demo logins band karo (purani DB mein hon to deactivate).
        for old_name in ["demo_owner","demo_principal","demo_director"]:
            old=User.objects.filter(username=old_name).first()
            if old is not None:
                old.is_active=False; old.is_staff=False; old.is_superuser=False; old.save()
                m.Membership.objects.filter(user=old).delete()
        # Admin ko Django-admin access taake /admin/ demo mein dead end na ho.
        _admin=users["admin"]; _admin.is_staff=True; _admin.is_superuser=True; _admin.save()
        # Purani visibility settings (director/owner/principal) saaf karo.
        m.RoleVisibility.objects.filter(role__in=["director","owner","principal"]).delete()
        # Purani memberships/staff records Admin mein badal do.
        m.Membership.objects.filter(role__in=["director","owner","principal"]).update(role="admin")
        m.Staff.objects.filter(role_type__in=["director","principal"]).update(role_type="admin")
        role_map={"superhead":"super_head"}
        for role,u in users.items():
            mem,_=m.Membership.objects.get_or_create(user=u,tenant=t,defaults={"role":role_map.get(role,role)})
            if mem.role!=role_map.get(role,role): mem.role=role_map.get(role,role); mem.save(update_fields=["role"])
        _old_academy=User.objects.filter(username="academy_owner").first()
        if _old_academy is not None and not User.objects.filter(username="academy_admin").exists():
            _old_academy.username="academy_admin"; _old_academy.save(update_fields=["username"])
        other=user("academy_admin","academy@demo.local")
        _mem,_=m.Membership.objects.get_or_create(user=other,tenant=t2,defaults={"role":"admin"})
        if _mem.role!="admin": _mem.role="admin"; _mem.save(update_fields=["role"])
        campus,_=m.Campus.objects.get_or_create(tenant=t,name="Main Campus",defaults={"city":"Lahore"})
        yr,_=m.AcademicYear.objects.get_or_create(tenant=t,name="2026-27",defaults={"start_date":"2026-08-01","end_date":"2027-05-31","is_current":True})
        grade,_=m.GradeLevel.objects.get_or_create(tenant=t,name="Grade 9")
        grade2,_=m.GradeLevel.objects.get_or_create(tenant=t2,name="Grade 5")
        sec,_=m.Section.objects.get_or_create(tenant=t,grade=grade,name="A")
        for code,name in [("MATH","Mathematics"),("ENG","English"),("SCI","Science")]: m.Subject.objects.get_or_create(tenant=t,code=code,defaults={"name":name})
        teacher=seed_staff(t,"Ayesha Khan","teacher","teacher@demo.local","0300-1112233",users["teacher"])
        seed_staff(t,"Bilal Ahmed","accountant","acc@demo.local","0300-2223344",users["accountant"])
        students=[]
        for i,name in enumerate(["Ali Raza","Fatima Noor","Usman Tariq","Zainab Ali","Hassan Javed","Maryam Siddiqui","Omar Farooq","Aisha Malik","Hamza Shah","Noor Fatima"],1):
            s,_=m.Student.objects.get_or_create(tenant=t,admission_no=f"DS-{i:03d}",defaults={"full_name":name,"grade":grade,"section":sec})
            students.append(s)
            g,_=m.Guardian.objects.get_or_create(tenant=t,full_name=f"Guardian of {name}",defaults={"phone":"0300-0000000"})
            m.GuardianStudentLink.objects.get_or_create(tenant=t,guardian=g,student=s,defaults={"relation":"Father"})
        seed_staff(t,"Dr. Sarah Ahmed","admin","sarah@demo.local","0300-3334455",users["admin"])
        seed_staff(t,"Muhammad Aslam","admin","admin@demo.local","0300-4445566")
        # Link the demo guardian login to Ali Raza's guardian record (own-child access)
        _link=m.GuardianStudentLink.objects.filter(tenant=t,student=students[0]).select_related("guardian").first()
        if _link and _link.guardian.user_id!=users["guardian"].id:
            _link.guardian.user=users["guardian"]; _link.guardian.save(update_fields=["user"])
        # Second tenant student (isolation proof in seed)
        m.Student.objects.get_or_create(tenant=t2,admission_no="DA-001",defaults={"full_name":"Karachi Only Student","grade":grade2})
        m.AdmissionApplication.objects.get_or_create(tenant=t,applicant_name="New Applicant One",defaults={"grade":grade,"source":"online","status":"pending"})
        m.AdmissionApplication.objects.get_or_create(tenant=t,applicant_name="New Applicant Two",defaults={"grade":grade,"source":"manual","status":"pending"})
        fs,_=m.FeeStructure.objects.get_or_create(tenant=t,name="Grade 9 Monthly Fees",defaults={"grade":grade,"academic_year":yr})
        m.FeeItem.objects.get_or_create(tenant=t,structure=fs,name="Tuition",defaults={"amount":Decimal("15000")})
        m.FeeItem.objects.get_or_create(tenant=t,structure=fs,name="Exam Fee",defaults={"amount":Decimal("2000")})
        today=timezone.localdate()
        from datetime import timedelta as _td0
        sess,_=m.AttendanceSession.objects.get_or_create(tenant=t,grade=grade,section=sec,date=today,defaults={"taken_by":users["teacher"]})
        for i,s in enumerate(students):
            if i<6: issue,due=today-_td0(days=20),today-_td0(days=5)      # paid in full
            elif i<8: issue,due=today-_td0(days=20),today-_td0(days=5)    # part-paid, overdue
            else: issue,due=today-_td0(days=3),today+_td0(days=7)         # unpaid, still current
            inv=m.Invoice.objects.filter(tenant=t,student=s).order_by("id").first()
            if inv is None:
                inv=m.Invoice.objects.create(tenant=t,student=s,issue_date=issue,due_date=due,currency="PKR")
            elif inv.issue_date!=issue or inv.due_date!=due:
                inv.issue_date=issue; inv.due_date=due; inv.save(update_fields=["issue_date","due_date"])
            if not inv.lines.exists(): m.InvoiceLine.objects.create(tenant=t,invoice=inv,description="Tuition + Exam Fee",amount=Decimal("17000"))
            if i<6: m.Payment.objects.get_or_create(tenant=t,invoice=inv,defaults={"amount":Decimal("17000"),"method":"cash"})
            elif i<8: m.Payment.objects.get_or_create(tenant=t,invoice=inv,defaults={"amount":Decimal("10000"),"method":"bank"})
            st="present" if i<8 else ("late" if i==8 else "absent")
            m.AttendanceRecord.objects.get_or_create(tenant=t,session=sess,student=s,defaults={"status":st})
        # ---- Phase: Timetable ----
        room1,_=m.Room.objects.get_or_create(tenant=t,code="R-101",defaults={"name":"Classroom 101","campus":campus,"capacity":40})
        room2,_=m.Room.objects.get_or_create(tenant=t,code="R-102",defaults={"name":"Classroom 102","campus":campus,"capacity":30})
        teacher2=seed_staff(t,"Imran Sheikh","teacher","imran@demo.local","0300-5556677")
        accountant=m.Staff.objects.get(tenant=t,full_name="Bilal Ahmed")
        subjects={s.code:s for s in m.Subject.objects.filter(tenant=t)}
        for wd in range(5):
            m.TeacherAvailability.objects.get_or_create(tenant=t,staff=teacher,weekday=wd,start_time="08:00",end_time="14:00")
            m.TeacherAvailability.objects.get_or_create(tenant=t,staff=teacher2,weekday=wd,start_time="08:00",end_time="14:00")
        base_slots=[("MATH",teacher,room1),("ENG",teacher2,room2),("SCI",teacher,room1)]
        period_times=[("08:00","08:45"),("08:45","09:30"),("09:45","10:30")]
        for wd in range(5):
            rotated=base_slots[wd%3:]+base_slots[:wd%3]  # Mon-Fri order differs
            for per,((code,teach,room),(st,en)) in enumerate(zip(rotated,period_times),1):
                m.TimetableSlot.objects.update_or_create(tenant=t,section=sec,weekday=wd,period_number=per,
                    defaults={"subject":subjects[code],"teacher":teach,"room":room,"start_time":st,"end_time":en,"academic_year":yr})
        # ---- Phase: Payroll ----
        hra,_=m.SalaryComponent.objects.get_or_create(tenant=t,name="House Rent Allowance",defaults={"component_type":"allowance","calc_type":"percent","amount":Decimal("30")})
        transport,_=m.SalaryComponent.objects.get_or_create(tenant=t,name="Transport Allowance",defaults={"component_type":"allowance","calc_type":"fixed","amount":Decimal("5000")})
        pf,_=m.SalaryComponent.objects.get_or_create(tenant=t,name="Provident Fund",defaults={"component_type":"deduction","calc_type":"percent","amount":Decimal("5")})
        tax,_=m.SalaryComponent.objects.get_or_create(tenant=t,name="Income Tax",defaults={"component_type":"deduction","calc_type":"fixed","amount":Decimal("3000")})
        for staff,basic in [(teacher,Decimal("80000")),(accountant,Decimal("60000"))]:
            ss,_=m.StaffSalary.objects.get_or_create(tenant=t,staff=staff,defaults={"basic_salary":basic})
            ss.components.set([hra,transport,pf,tax])
        period,_=m.PayrollPeriod.objects.get_or_create(tenant=t,month=12,year=2026,defaults={"status":"draft"})
        period.generate_payslips()
        # ---- Phase 3: Exams & Results ----
        scale,_=m.GradeScale.objects.get_or_create(tenant=t,name="Standard 4.0 Scale",defaults={"is_default":True})
        scale.is_default=True; scale.save(update_fields=["is_default"])
        for grade,lo,hi,gpa in [("A+",Decimal("90"),Decimal("100"),Decimal("4.00")),("A",Decimal("80"),Decimal("90"),Decimal("3.70")),("B",Decimal("70"),Decimal("80"),Decimal("3.00")),("C",Decimal("60"),Decimal("70"),Decimal("2.50")),("D",Decimal("40"),Decimal("60"),Decimal("2.00")),("F",Decimal("0"),Decimal("40"),Decimal("0.00"))]:
            m.GradeBand.objects.update_or_create(tenant=t,scale=scale,grade=grade,defaults={"min_percent":lo,"max_percent":hi,"gpa":gpa})
        exam,_=m.Exam.objects.get_or_create(tenant=t,name="Mid-Term 2026",defaults={"academic_year":yr,"exam_type":"midterm","start_date":"2026-10-05","end_date":"2026-10-09","status":"draft"})
        exam_subjects={}
        for i,code in enumerate(["MATH","ENG","SCI"]):
            es,_=m.ExamSubject.objects.get_or_create(tenant=t,exam=exam,subject=subjects[code],section=sec,defaults={"max_marks":Decimal("100"),"pass_marks":Decimal("40"),"exam_date":f"2026-10-0{5+i*2}"})
            exam_subjects[code]=es
        marks_plan=[(85,78,92),(72,81,69),(64,58,71),(88,91,86),(91,84,95),(55,62,58),(47,52,44),(79,73,81),(68,77,63),(35,55,48)]
        for stu,plan_marks in zip(students,marks_plan):
            for code,val in zip(["MATH","ENG","SCI"],plan_marks):
                mk,_=m.Mark.objects.get_or_create(tenant=t,exam_subject=exam_subjects[code],student=stu,defaults={"marks_obtained":Decimal(val)})
                if mk.marks_obtained!=Decimal(val): mk.marks_obtained=Decimal(val); mk.save(update_fields=["marks_obtained"])
        exam.compute_results()
        m.StudentResult.objects.filter(tenant=t,exam=exam,status="draft").update(status="approved")
        m.StudentResult.objects.filter(tenant=t,exam=exam,status="approved").update(status="published")
        if exam.status!="published": exam.status="published"; exam.save(update_fields=["status"])
        # ---- Phase 4: LMS & Assignments ----
        from datetime import datetime as _dt, timezone as _dttz
        def ts(y,mo,d,h=10): return _dt(y,mo,d,h,0,tzinfo=_dttz.utc)
        # Link the generic demo_student login to Ali Raza's record (own-record access)
        if students[0].user_id!=users["student"].id: students[0].user=users["student"]; students[0].save(update_fields=["user"])
        sci=subjects["SCI"]
        course,_=m.CourseSpace.objects.get_or_create(tenant=t,subject=sci,section=sec,defaults={"teacher":teacher,"title":"Science — Grade 9 A","description":"Science course space for Grade 9 A: lessons, assignments and quizzes.","is_published":True})
        if not course.is_published: course.is_published=True; course.save(update_fields=["is_published"])
        mod1,_=m.LearningModule.objects.get_or_create(tenant=t,course_space=course,order=1,defaults={"title":"Plants & Photosynthesis"})
        mod2,_=m.LearningModule.objects.get_or_create(tenant=t,course_space=course,order=2,defaults={"title":"Force & Motion"})
        for mod,order,title,rtype,url in [
            (mod1,1,"Introduction to Photosynthesis","video","https://example.org/videos/intro-photosynthesis"),
            (mod1,2,"Leaf Structure & Chlorophyll","document","https://example.org/docs/leaf-structure"),
            (mod2,1,"Newton's Laws of Motion","link","https://example.org/articles/newtons-laws"),
            (mod2,2,"Friction in Daily Life","document","https://example.org/docs/friction")]:
            m.Lesson.objects.get_or_create(tenant=t,module=mod,order=order,defaults={"title":title,"content":f"Lesson notes for {title}.","resource_url":url,"resource_type":rtype})
        a1,_=m.Assignment.objects.get_or_create(tenant=t,course_space=course,title="Photosynthesis Worksheet",defaults={"instructions":"Answer all questions on photosynthesis. Draw and label a leaf diagram.","due_date":ts(2026,12,20,23),"max_marks":Decimal("20"),"created_by":users["teacher"]})
        a2,_=m.Assignment.objects.get_or_create(tenant=t,course_space=course,title="Force & Motion Problems",defaults={"instructions":"Solve the 5 numerical problems on force and motion. Show all working.","due_date":ts(2026,12,5,23),"max_marks":Decimal("10"),"created_by":users["teacher"]})
        def seed_sub(assignment,student,when,marks=None,feedback=""):
            sub,_=m.Submission.objects.get_or_create(tenant=t,assignment=assignment,student=student,defaults={"submission_text":f"{assignment.title} — submitted by {student.full_name}."})
            sub.submission_text=sub.submission_text or f"{assignment.title} — submitted by {student.full_name}."
            sub.submitted_at=when; sub.save()
            if marks is not None and sub.status!="graded": sub.grade(Decimal(marks),feedback,users["teacher"])
            return sub
        seed_sub(a1,students[0],ts(2026,12,8),17,"Well structured answers. Good diagrams.")
        seed_sub(a1,students[1],ts(2026,12,8),18,"Excellent work throughout.")
        seed_sub(a1,students[4],ts(2026,12,9),19,"Outstanding — near perfect.")
        seed_sub(a1,students[2],ts(2026,12,9))
        seed_sub(a2,students[0],ts(2026,12,4),8,"Good attempt; check units in Q3.")
        seed_sub(a2,students[3],ts(2026,12,7),7,"Correct method, but submitted late.")
        seed_sub(a2,students[6],ts(2026,12,8))
        quiz,_=m.Quiz.objects.get_or_create(tenant=t,course_space=course,title="Science Quiz 1",defaults={"description":"Quick check: photosynthesis and force."})
        qobjs=[]
        for order,(qtext,opts,correct) in enumerate([
            ("Which gas do plants absorb for photosynthesis?",["Oxygen","Carbon dioxide","Nitrogen","Hydrogen"],1),
            ("What is the SI unit of force?",["Joule","Watt","Newton","Pascal"],2),
            ("Photosynthesis mainly takes place in which part of the plant?",["Roots","Stem","Leaves","Flowers"],2)],1):
            q,_=m.QuizQuestion.objects.get_or_create(tenant=t,quiz=quiz,order=order,defaults={"question_text":qtext,"options":opts,"correct_option":correct})
            qobjs.append(q)
        def seed_attempt(student,answers):
            att,_=m.QuizAttempt.objects.get_or_create(tenant=t,quiz=quiz,student=student,defaults={"answers":answers})
            if att.answers!=answers: att.answers=answers
            att.compute_score(); att.save(); return att
        seed_attempt(students[0],{str(qobjs[0].pk):1,str(qobjs[1].pk):2,str(qobjs[2].pk):2})
        seed_attempt(students[1],{str(qobjs[0].pk):1,str(qobjs[1].pk):2,str(qobjs[2].pk):0})
        seed_attempt(students[4],{str(qobjs[0].pk):0,str(qobjs[1].pk):2,str(qobjs[2].pk):0})
        # ---- Phase 5: Operations ----
        from datetime import date as _date, timedelta as _td
        bus,_=m.Vehicle.objects.get_or_create(tenant=t,registration="LEA-2026-101",defaults={"vehicle_type":"bus","capacity":40,"driver_name":"Muhammad Rafique","driver_staff":teacher2})
        van,_=m.Vehicle.objects.get_or_create(tenant=t,registration="LEA-2026-202",defaults={"vehicle_type":"van","capacity":25,"driver_name":"Shahid Mehmood"})
        route,_=m.TransportRoute.objects.get_or_create(tenant=t,name="Route 1 — Gulberg",defaults={"description":"Gulberg to Main Campus morning/evening route."})
        for order,stop in enumerate(["Gulberg Main Boulevard","Model Town Link Road","Campus Gate"],1):
            m.RouteStop.objects.get_or_create(tenant=t,route=route,order=order,defaults={"name":stop})
        m.TransportAllocation.objects.get_or_create(tenant=t,student=students[0],defaults={"route":route,"vehicle":bus,"stop_name":"Gulberg Main Boulevard"})
        m.TransportAllocation.objects.get_or_create(tenant=t,student=students[1],defaults={"route":route,"vehicle":bus,"stop_name":"Model Town Link Road"})
        m.TransportAllocation.objects.get_or_create(tenant=t,student=students[2],defaults={"route":route,"vehicle":van,"stop_name":"Campus Gate"})
        lib_items={}
        for title,author,cat,copies in [("Mathematics Grade 9","A. Rahman","Textbook",3),("English Reader 9","J. Smith","Textbook",2),("Science Explorer","S. Iqbal","Reference",2),("Urdu Adab","M. Aslam","Literature",1),("Pakistan Studies","K. Aziz","Textbook",4)]:
            item,_=m.LibraryItem.objects.get_or_create(tenant=t,title=title,defaults={"author":author,"category":cat,"total_copies":copies})
            lib_items[title]=item
        loan1,_=m.Loan.objects.get_or_create(tenant=t,item=lib_items["Mathematics Grade 9"],student=students[0],defaults={"issue_date":today-_td(days=2),"due_date":today+_td(days=12)})
        loan_ret,_=m.Loan.objects.get_or_create(tenant=t,item=lib_items["Science Explorer"],student=students[1],defaults={"issue_date":_date(2026,11,20),"due_date":_date(2026,11,27)})
        if loan_ret.return_date is None: loan_ret.return_book(_date(2026,11,30))  # 3 days late -> fine PKR 30.00
        loan_od,_=m.Loan.objects.get_or_create(tenant=t,item=lib_items["Urdu Adab"],student=students[2],defaults={"issue_date":today-_td(days=20),"due_date":today-_td(days=6)})  # still out, overdue
        if loan_od.return_date is None and loan_od.due_date!=today-_td(days=6):
            loan_od.issue_date=today-_td(days=20); loan_od.due_date=today-_td(days=6)
            loan_od.save(update_fields=["issue_date","due_date"])
        inv_items={}
        for name,cat,threshold in [("A4 Paper Ream","Stationery",10),("Whiteboard Markers","Stationery",5),("Lab Chemicals Set","Laboratory",5)]:
            it,_=m.InventoryItem.objects.get_or_create(tenant=t,name=name,defaults={"category":cat,"unit":"pcs","low_stock_threshold":threshold})
            inv_items[name]=it
        def seed_movement(item,mtype,qty,reason):
            exists=item.movements.filter(movement_type=mtype,quantity=qty,reason=reason).exists()
            if not exists: m.StockMovement.objects.create(tenant=t,item=item,movement_type=mtype,quantity=qty,reason=reason,created_by=users["admin"])
        paper=inv_items["A4 Paper Ream"]
        if paper.movements.count()==0:
            seed_movement(paper,"in",100,"Term start purchase"); seed_movement(paper,"out",95,"Exam printing")  # -> 5 left, low stock (threshold 10)
        markers=inv_items["Whiteboard Markers"]
        if markers.movements.count()==0:
            seed_movement(markers,"in",50,"Term start purchase"); seed_movement(markers,"out",10,"Classroom issue")  # -> 40
        chem=inv_items["Lab Chemicals Set"]
        if chem.movements.count()==0:
            seed_movement(chem,"in",12,"Science lab restock")  # -> 12
        hostel,_=m.Hostel.objects.get_or_create(tenant=t,name="Boys Hostel A",defaults={"gender":"boys"})
        hr1,_=m.HostelRoom.objects.get_or_create(tenant=t,hostel=hostel,room_number="101",defaults={"capacity":2})
        hr2,_=m.HostelRoom.objects.get_or_create(tenant=t,hostel=hostel,room_number="102",defaults={"capacity":2})
        m.RoomAllocation.objects.get_or_create(tenant=t,student=students[0],defaults={"room":hr1,"check_in":_date(2026,9,1)})
        m.RoomAllocation.objects.get_or_create(tenant=t,student=students[1],defaults={"room":hr1,"check_in":_date(2026,9,1)})
        m.RoomAllocation.objects.get_or_create(tenant=t,student=students[2],defaults={"room":hr2,"check_in":_date(2026,9,1)})
        merit,_=m.CertificateTemplate.objects.get_or_create(tenant=t,name="Merit Certificate",defaults={"cert_type":"merit","body_template":"Awarded to {student_name} for outstanding academic performance. Serial: {serial_number}"})
        m.IssuedCertificate.objects.get_or_create(tenant=t,template=merit,student=students[4],defaults={"issue_date":_date(2026,11,15)})
        m.IssuedCertificate.objects.get_or_create(tenant=t,template=merit,student=students[0],defaults={"issue_date":_date(2026,11,15)})
        # ---- Phase 7: Integrations & Mobile Readiness (stubs only) ----
        for channel,provider,config in [
            ("email","Local SMTP Stub",{"host":"localhost","port":587,"api_key":"demo-secret-not-real"}),
            ("sms","Local SMS Stub",{"sender_id":"EDUCORE","api_token":"demo-secret-not-real"}),
            ("whatsapp","Local WhatsApp Stub",{"phone_number_id":"demo-only","access_token":"demo-secret-not-real"})]:
            m.IntegrationConfig.objects.get_or_create(tenant=t,channel=channel,defaults={"provider_name":provider,"is_enabled":False,"config":config})
        fee_student=students[8]
        fee_guardian=m.GuardianStudentLink.objects.filter(tenant=t,student=fee_student).select_related("guardian").first().guardian
        m.OutboundMessage.objects.get_or_create(tenant=t,channel="whatsapp",template="fee_reminder",student=fee_student,defaults={"recipient":fee_guardian.phone,"subject":f"Fee reminder for {fee_student.full_name}","body":f"Dear guardian, this is a queued local demo reminder for {fee_student.full_name} at {t.name}. It has not been sent.","status":"queued","stub_note":"Seeded local queue record only — not dispatched and not sent."})
        from datetime import datetime as _dt2, timezone as _tz2
        m.Event.objects.get_or_create(tenant=t,title="Parent Teacher Meeting",defaults={"starts_at":_dt2(2026,12,15,10,0,tzinfo=_tz2.utc),"ends_at":_dt2(2026,12,15,11,0,tzinfo=_tz2.utc),"attendees":"Grade 9 A guardians and teachers","location":"Main Campus","description":"Term progress discussion."})
        m.QRAttendanceSession.objects.get_or_create(tenant=t,section=sec,date=today,defaults={"created_by":users["admin"]})
        # ---- Subscriptions (Super Head): ek expiring soon, ek active misaal ----
        from datetime import timedelta as _tds
        def seed_subscription(tenant,plan_name,start,end,amount,email):
            sub=m.Subscription.objects.filter(tenant=tenant).order_by("id").first()
            if sub is None:
                sub=m.Subscription(tenant=tenant)
            sub.plan_name=plan_name; sub.start_date=start; sub.end_date=end
            sub.amount=amount; sub.currency="PKR"; sub.contact_email=email
            sub.is_deleted=False; sub.deleted_at=None; sub.save()
            tenant.subscription_status="active"; tenant.save(update_fields=["subscription_status"])
            return sub
        seed_subscription(t,"Professional",today-_tds(days=29),today+_tds(days=1),Decimal("25000"),"admin@demo.local")
        seed_subscription(t2,"Starter",today-_tds(days=10),today+_tds(days=20),Decimal("10000"),"academy@demo.local")
        m.Announcement.objects.get_or_create(tenant=t,title="Welcome to EduCore AI Pilot",defaults={"body":"Demo announcement for parents and staff.","audience":"all"})
        self.stdout.write(self.style.SUCCESS(f"Seed done. Tenant1={t.name} students={m.Student.objects.filter(tenant=t).count()} | Tenant2={t2.name} students={m.Student.objects.filter(tenant=t2).count()} | Demo password for all demo users: {PW}"))
