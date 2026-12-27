from django.db import models
from django.utils import timezone
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from decimal import Decimal
import uuid

# Ali ka faisla (27 Dec 2026): Owner, Principal aur Admin ek hi banda hai ->
# ek hi "admin" management role/portal. Director role khatam. Super Head = Ali.
ROLES=[("super_head","Super Head"),("admin","Admin"),("accountant","Accountant"),("teacher","Teacher"),("student","Student"),("guardian","Guardian")]
LEGACY_ROLE_MAP={"owner":"admin","principal":"admin","director":"admin"}

class Plan(models.Model):
    name=models.CharField(max_length=60,unique=True)
    max_students=models.PositiveIntegerField(default=100)
    max_staff=models.PositiveIntegerField(default=20)
    price_monthly=models.DecimalField(max_digits=10,decimal_places=2,default=Decimal("0.00"))
    currency=models.CharField(max_length=3,default="PKR")
    def __str__(self): return self.name

class Tenant(models.Model):
    name=models.CharField(max_length=200); slug=models.SlugField(unique=True)
    plan=models.ForeignKey(Plan,on_delete=models.PROTECT,related_name="tenants",null=True,blank=True)
    subscription_status=models.CharField(max_length=20,choices=[("trial","Trial"),("active","Active"),("suspended","Suspended"),("cancelled","Cancelled")],default="trial")
    currency=models.CharField(max_length=3,default="PKR")
    created_at=models.DateTimeField(auto_now_add=True)
    is_deleted=models.BooleanField(default=False,db_index=True)  # soft delete (archive)
    deleted_at=models.DateTimeField(null=True,blank=True)
    def __str__(self): return self.name

class Membership(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="memberships")
    tenant=models.ForeignKey(Tenant,on_delete=models.CASCADE,related_name="memberships")
    role=models.CharField(max_length=20,choices=ROLES)
    class Meta: unique_together=("user","tenant")

class LoginAttempt(models.Model):
    """Every web/API login attempt, for account-based throttling + audit.

    Counting is by account (username), not only IP, so distributed guessing
    against one account is still slowed. No hard lock: progressive delay +
    math CAPTCHA after repeated failures. On ephemeral SQLite this is
    per-instance; with permanent PostgreSQL it becomes shared automatically.
    """
    user=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="login_attempts")
    username=models.CharField(max_length=150,db_index=True)
    ip_address=models.GenericIPAddressField(null=True,blank=True)
    success=models.BooleanField(default=False)
    created_at=models.DateTimeField(auto_now_add=True,db_index=True)
    class Meta: ordering=["-created_at"]
    def __str__(self): return f"{self.username} {'ok' if self.success else 'failed'} {self.created_at:%Y-%m-%d %H:%M}"

class AuditEvent(models.Model):
    tenant=models.ForeignKey(Tenant,on_delete=models.CASCADE,related_name="audit_events",null=True,blank=True)
    actor=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True)
    action=models.CharField(max_length=100); target_type=models.CharField(max_length=60,blank=True); target_id=models.CharField(max_length=60,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta: ordering=["-created_at"]
    @classmethod
    def log(cls,tenant,actor,action,target=None):
        tid=str(getattr(target,"pk","") or ""); return cls.objects.create(tenant=tenant,actor=actor if getattr(actor,"is_authenticated",False) else None,action=action,target_type=type(target).__name__ if target else "",target_id=tid)

class TenantOwned(models.Model):
    tenant=models.ForeignKey(Tenant,on_delete=models.CASCADE)
    created_at=models.DateTimeField(auto_now_add=True)
    # Soft delete: portal "Remove" sets this flag; Undo clears it. Rows are
    # never hard-deleted from the portal, so history/audit stay intact.
    is_deleted=models.BooleanField(default=False,db_index=True)
    deleted_at=models.DateTimeField(null=True,blank=True)
    class Meta: abstract=True

class Campus(TenantOwned):
    name=models.CharField(max_length=120); city=models.CharField(max_length=80,blank=True)
    def __str__(self): return self.name
class AcademicYear(TenantOwned):
    name=models.CharField(max_length=40); start_date=models.DateField(); end_date=models.DateField(); is_current=models.BooleanField(default=False)
class GradeLevel(TenantOwned):
    name=models.CharField(max_length=60)
    class Meta: unique_together=("tenant","name")
    def __str__(self): return self.name
# Alias name used in blueprint wording
ClassGroup=GradeLevel
class Section(TenantOwned):
    grade=models.ForeignKey(GradeLevel,on_delete=models.CASCADE,related_name="sections"); name=models.CharField(max_length=20)
    class Meta: unique_together=("tenant","grade","name")
class Subject(TenantOwned):
    name=models.CharField(max_length=80); code=models.CharField(max_length=20)
    class Meta: unique_together=("tenant","code")
class Staff(TenantOwned):
    user=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="staff_profiles")
    full_name=models.CharField(max_length=120); role_type=models.CharField(max_length=20,choices=[("teacher","Teacher"),("admin","Admin"),("accountant","Accountant"),("other","Other")],default="teacher")
    email=models.EmailField(blank=True); phone=models.CharField(max_length=30,blank=True)
    department=models.CharField(max_length=80,blank=True); subject=models.CharField(max_length=80,blank=True,help_text="Main subject taught (teachers)")
    def __str__(self): return self.full_name
class Guardian(TenantOwned):
    user=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="guardian_records")
    full_name=models.CharField(max_length=120); phone=models.CharField(max_length=30,blank=True); email=models.EmailField(blank=True)
class Student(TenantOwned):
    user=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="student_records")
    admission_no=models.CharField(max_length=40); full_name=models.CharField(max_length=120)
    grade=models.ForeignKey(GradeLevel,on_delete=models.SET_NULL,null=True,blank=True,related_name="students")
    section=models.ForeignKey(Section,on_delete=models.SET_NULL,null=True,blank=True,related_name="students")
    status=models.CharField(max_length=20,choices=[("active","Active"),("inactive","Inactive"),("graduated","Graduated")],default="active")
    date_of_birth=models.DateField(null=True,blank=True)
    class Meta: unique_together=("tenant","admission_no")
    def clean(self):
        if self.tenant_id and self.tenant.plan_id:
            qs=Student.objects.filter(tenant=self.tenant,status="active",is_deleted=False)
            if self.pk: qs=qs.exclude(pk=self.pk)
            if qs.count()>=self.tenant.plan.max_students: raise ValidationError("Plan student limit reached for this tenant.")
    def save(self,*a,**k): self.full_clean(); super().save(*a,**k)
    def __str__(self): return f"{self.admission_no} - {self.full_name}"
class GuardianStudentLink(TenantOwned):
    guardian=models.ForeignKey(Guardian,on_delete=models.CASCADE,related_name="links"); student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="guardian_links"); relation=models.CharField(max_length=40,default="Parent")
    class Meta: unique_together=("tenant","guardian","student")
class AdmissionApplication(TenantOwned):
    applicant_name=models.CharField(max_length=120); grade=models.ForeignKey(GradeLevel,on_delete=models.SET_NULL,null=True,blank=True)
    source=models.CharField(max_length=10,choices=[("online","Online"),("manual","Manual")],default="manual")
    status=models.CharField(max_length=20,choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected"),("enrolled","Enrolled")],default="pending")
    converted_student=models.ForeignKey(Student,on_delete=models.SET_NULL,null=True,blank=True,related_name="source_application")
    def convert(self,admission_no=None):
        if self.converted_student_id: return self.converted_student
        if self.status=="rejected": raise ValidationError("Rejected application cannot be enrolled.")
        adm=admission_no or f"ADM-{self.pk or uuid.uuid4().hex[:6]}"
        existing=Student.objects.filter(tenant=self.tenant,admission_no=adm).first()
        if existing: student=existing
        else: student=Student.objects.create(tenant=self.tenant,admission_no=adm,full_name=self.applicant_name,grade=self.grade)
        self.converted_student=student; self.status="enrolled"; self.save(update_fields=["converted_student","status"]); return student
class AttendanceSession(TenantOwned):
    grade=models.ForeignKey(GradeLevel,on_delete=models.CASCADE); section=models.ForeignKey(Section,on_delete=models.SET_NULL,null=True,blank=True)
    date=models.DateField(); taken_by=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True)
    class Meta: unique_together=("tenant","grade","section","date")
class AttendanceRecord(TenantOwned):
    session=models.ForeignKey(AttendanceSession,on_delete=models.CASCADE,related_name="records"); student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="attendance_records")
    status=models.CharField(max_length=10,choices=[("present","Present"),("absent","Absent"),("late","Late"),("leave","Leave")],default="present")
    correction_reason=models.CharField(max_length=255,blank=True)
    class Meta: unique_together=("tenant","session","student")
class FeeStructure(TenantOwned):
    grade=models.ForeignKey(GradeLevel,on_delete=models.SET_NULL,null=True,blank=True); name=models.CharField(max_length=120); academic_year=models.ForeignKey(AcademicYear,on_delete=models.SET_NULL,null=True,blank=True)
class FeeItem(TenantOwned):
    structure=models.ForeignKey(FeeStructure,on_delete=models.CASCADE,related_name="items"); name=models.CharField(max_length=80); amount=models.DecimalField(max_digits=12,decimal_places=2)
class Invoice(TenantOwned):
    student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="invoices"); issue_date=models.DateField(); due_date=models.DateField(); currency=models.CharField(max_length=3,default="PKR")
    @property
    def total(self): return sum((l.amount for l in self.lines.all() if not l.is_deleted),Decimal("0.00"))
    @property
    def paid(self): return sum((p.amount for p in self.payments.all() if not p.is_deleted and not p.is_reversed),Decimal("0.00"))
    @property
    def balance(self): return self.total-self.paid
    @property
    def status(self): return "paid" if self.balance<=0 and self.total>0 else ("partial" if self.paid>0 else "unpaid")
class InvoiceLine(TenantOwned):
    invoice=models.ForeignKey(Invoice,on_delete=models.CASCADE,related_name="lines"); description=models.CharField(max_length=200); amount=models.DecimalField(max_digits=12,decimal_places=2)
class Payment(TenantOwned):
    invoice=models.ForeignKey(Invoice,on_delete=models.CASCADE,related_name="payments"); amount=models.DecimalField(max_digits=12,decimal_places=2)
    method=models.CharField(max_length=20,choices=[("cash","Cash"),("bank","Bank Transfer"),("online","Online (provider ref only)")],default="cash")
    provider_reference=models.CharField(max_length=80,blank=True,help_text="Provider reference only - never raw card data")
    is_reversed=models.BooleanField(default=False,help_text="Reversed payments do not count towards the invoice balance")
    received_at=models.DateTimeField(auto_now_add=True)
    def clean(self):
        if self.amount<=0: raise ValidationError("Payment amount must be positive.")
    def save(self,*a,**k):
        super().save(*a,**k)
        Receipt.objects.get_or_create(tenant=self.tenant,payment=self,defaults={"receipt_no":f"REC-{self.pk:06d}"})
class Receipt(TenantOwned):
    payment=models.OneToOneField(Payment,on_delete=models.CASCADE,related_name="receipt"); receipt_no=models.CharField(max_length=30,unique=True); issued_at=models.DateTimeField(auto_now_add=True)
class Announcement(TenantOwned):
    title=models.CharField(max_length=200); body=models.TextField(); audience=models.CharField(max_length=40,default="all")

# ---------------- Phase: Timetable ----------------
WEEKDAYS=[(0,"Monday"),(1,"Tuesday"),(2,"Wednesday"),(3,"Thursday"),(4,"Friday"),(5,"Saturday"),(6,"Sunday")]
class Room(TenantOwned):
    campus=models.ForeignKey(Campus,on_delete=models.SET_NULL,null=True,blank=True,related_name="rooms")
    name=models.CharField(max_length=80); code=models.CharField(max_length=20); capacity=models.PositiveIntegerField(default=30)
    class Meta: unique_together=("tenant","code")
    def __str__(self): return f"{self.code} - {self.name}"
class TeacherAvailability(TenantOwned):
    staff=models.ForeignKey(Staff,on_delete=models.CASCADE,related_name="availabilities")
    weekday=models.IntegerField(choices=WEEKDAYS); start_time=models.TimeField(); end_time=models.TimeField()
    class Meta: unique_together=("tenant","staff","weekday","start_time","end_time")
    def clean(self):
        if self.start_time and self.end_time and self.end_time<=self.start_time: raise ValidationError("Availability end_time must be after start_time.")
class TimetableSlot(TenantOwned):
    section=models.ForeignKey(Section,on_delete=models.CASCADE,related_name="timetable_slots")
    subject=models.ForeignKey(Subject,on_delete=models.CASCADE,related_name="timetable_slots")
    teacher=models.ForeignKey(Staff,on_delete=models.CASCADE,related_name="timetable_slots")
    room=models.ForeignKey(Room,on_delete=models.CASCADE,related_name="timetable_slots")
    academic_year=models.ForeignKey(AcademicYear,on_delete=models.SET_NULL,null=True,blank=True,related_name="timetable_slots")
    weekday=models.IntegerField(choices=WEEKDAYS); period_number=models.PositiveIntegerField(default=1)
    start_time=models.TimeField(); end_time=models.TimeField()
    class Meta: ordering=["weekday","start_time"]
    def clean(self):
        super().clean()
        if self.start_time and self.end_time and self.end_time<=self.start_time:
            raise ValidationError("Slot end_time must be after start_time.")
        if not self.tenant_id: return
        qs=TimetableSlot.objects.filter(tenant_id=self.tenant_id,weekday=self.weekday,start_time__lt=self.end_time,end_time__gt=self.start_time)
        if self.pk: qs=qs.exclude(pk=self.pk)
        if qs.filter(teacher_id=self.teacher_id).exists():
            raise ValidationError(f"Timetable conflict: teacher {self.teacher} is already booked on {self.get_weekday_display()} at an overlapping time.")
        if qs.filter(room_id=self.room_id).exists():
            raise ValidationError(f"Timetable conflict: room {self.room} is already booked on {self.get_weekday_display()} at an overlapping time.")
        if qs.filter(section_id=self.section_id).exists():
            raise ValidationError(f"Timetable conflict: section {self.section.grade} {self.section.name} already has a class on {self.get_weekday_display()} at an overlapping time.")
    def save(self,*a,**k): self.full_clean(); super().save(*a,**k)
    def __str__(self): return f"{self.get_weekday_display()} P{self.period_number} {self.subject} ({self.section})"

# ---------------- Phase: Payroll ----------------
class SalaryComponent(TenantOwned):
    name=models.CharField(max_length=80)
    component_type=models.CharField(max_length=12,choices=[("allowance","Allowance"),("deduction","Deduction")])
    calc_type=models.CharField(max_length=10,choices=[("fixed","Fixed amount"),("percent","Percent of basic")],default="fixed")
    amount=models.DecimalField(max_digits=12,decimal_places=2,help_text="Fixed amount, or percent value when calc_type=percent")
    class Meta: unique_together=("tenant","name")
    def value_for(self,basic):
        basic=Decimal(basic)
        if self.calc_type=="percent": return (basic*self.amount/Decimal("100")).quantize(Decimal("0.01"))
        return Decimal(self.amount).quantize(Decimal("0.01"))
class StaffSalary(TenantOwned):
    staff=models.ForeignKey(Staff,on_delete=models.CASCADE,related_name="salary_structures")
    basic_salary=models.DecimalField(max_digits=12,decimal_places=2)
    components=models.ManyToManyField(SalaryComponent,blank=True,related_name="salary_structures")
    class Meta: unique_together=("tenant","staff")
class PayrollPeriod(TenantOwned):
    month=models.PositiveIntegerField(); year=models.PositiveIntegerField()
    status=models.CharField(max_length=12,choices=[("draft","Draft"),("approved","Approved"),("paid","Paid")],default="draft")
    class Meta: unique_together=("tenant","month","year"); ordering=["-year","-month"]
    def __str__(self): return f"{self.year}-{self.month:02d} ({self.status})"
    def generate_payslips(self):
        slips=[]
        for ss in StaffSalary.objects.filter(tenant=self.tenant,is_deleted=False,staff__is_deleted=False).select_related("staff").prefetch_related("components"):
            basic=Decimal(ss.basic_salary).quantize(Decimal("0.01"))
            allow=Decimal("0.00"); ded=Decimal("0.00"); breakdown=[]
            for comp in ss.components.all():
                val=comp.value_for(basic); breakdown.append({"name":comp.name,"type":comp.component_type,"calc_type":comp.calc_type,"amount":str(val)})
                if comp.component_type=="allowance": allow+=val
                else: ded+=val
            gross=(basic+allow).quantize(Decimal("0.01")); net=(gross-ded).quantize(Decimal("0.01"))
            slip,_=Payslip.objects.update_or_create(tenant=self.tenant,period=self,staff=ss.staff,defaults={"basic_salary":basic,"allowances_total":allow,"deductions_total":ded,"gross_pay":gross,"net_pay":net,"breakdown":breakdown})
            slips.append(slip)
        return slips
class Payslip(TenantOwned):
    period=models.ForeignKey(PayrollPeriod,on_delete=models.CASCADE,related_name="payslips")
    staff=models.ForeignKey(Staff,on_delete=models.CASCADE,related_name="payslips")
    basic_salary=models.DecimalField(max_digits=12,decimal_places=2)
    allowances_total=models.DecimalField(max_digits=12,decimal_places=2,default=Decimal("0.00"))
    deductions_total=models.DecimalField(max_digits=12,decimal_places=2,default=Decimal("0.00"))
    gross_pay=models.DecimalField(max_digits=12,decimal_places=2,default=Decimal("0.00"))
    net_pay=models.DecimalField(max_digits=12,decimal_places=2,default=Decimal("0.00"))
    breakdown=models.JSONField(default=list,blank=True)
    class Meta: unique_together=("tenant","period","staff")

# ---------------- Phase 3: Exams & Results ----------------
class GradeScale(TenantOwned):
    name=models.CharField(max_length=80); is_default=models.BooleanField(default=False)
    class Meta: unique_together=("tenant","name")
    def __str__(self): return self.name
    def grade_for(self,percentage):
        """Map a percentage (Decimal) to the matching GradeBand of this scale, or None."""
        pct=Decimal(percentage)
        for band in self.bands.all().order_by("-min_percent"):
            lo=Decimal(band.min_percent); hi=Decimal(band.max_percent)
            if pct>=lo and (pct<hi or (hi==Decimal("100") and pct<=hi)):
                return band
        return None
class GradeBand(TenantOwned):
    scale=models.ForeignKey(GradeScale,on_delete=models.CASCADE,related_name="bands")
    grade=models.CharField(max_length=5); min_percent=models.DecimalField(max_digits=5,decimal_places=2)
    max_percent=models.DecimalField(max_digits=5,decimal_places=2); gpa=models.DecimalField(max_digits=3,decimal_places=2,default=Decimal("0.00"))
    class Meta: unique_together=("tenant","scale","grade"); ordering=["-min_percent"]
    def __str__(self): return f"{self.grade} ({self.min_percent}-{self.max_percent})"
class Exam(TenantOwned):
    academic_year=models.ForeignKey(AcademicYear,on_delete=models.SET_NULL,null=True,blank=True,related_name="exams")
    name=models.CharField(max_length=120); exam_type=models.CharField(max_length=40,default="midterm")
    start_date=models.DateField(null=True,blank=True); end_date=models.DateField(null=True,blank=True)
    status=models.CharField(max_length=12,choices=[("draft","Draft"),("published","Published")],default="draft")
    class Meta: ordering=["-created_at"]
    def __str__(self): return self.name
    def compute_results(self):
        """Generate/refresh stored StudentResult rows for every student with marks in this exam.
        Existing publication status is preserved on recompute; new results start as draft."""
        scale=GradeScale.objects.filter(tenant=self.tenant,is_default=True).first() or GradeScale.objects.filter(tenant=self.tenant).first()
        if scale is None: raise ValidationError("No grade scale configured for this tenant.")
        exam_subjects=list(self.subjects.select_related("subject","section").all())
        if not exam_subjects: return []
        student_ids=Mark.objects.filter(tenant=self.tenant,exam_subject__in=exam_subjects).values_list("student_id",flat=True).distinct()
        results=[]
        for sid in student_ids:
            student=Student.objects.filter(tenant=self.tenant,pk=sid).select_related("section").first()
            if student is None: continue
            marks={mk.exam_subject_id:mk for mk in Mark.objects.filter(tenant=self.tenant,student=student,exam_subject__in=exam_subjects).select_related("exam_subject__subject")}
            total_obt=Decimal("0"); total_max=Decimal("0"); detail=[]; all_pass=True
            for es in exam_subjects:
                if es.section_id and student.section_id and es.section_id!=student.section_id: continue
                mk=marks.get(es.pk)
                if mk is None: continue
                obt=Decimal(mk.marks_obtained); mx=Decimal(es.max_marks)
                pct=(obt*Decimal("100")/mx).quantize(Decimal("0.01")) if mx else Decimal("0.00")
                band=scale.grade_for(pct); passed=obt>=Decimal(es.pass_marks)
                if passed and band is not None and band.grade=="F":
                    band=scale.bands.filter(grade="D").first() or band
                if not passed: all_pass=False
                detail.append({"subject":es.subject.name,"code":es.subject.code,"marks_obtained":str(obt),"max_marks":str(mx),"percentage":str(pct),"grade":band.grade if band else "","gpa":str(band.gpa) if band else "0.00","passed":passed})
                total_obt+=obt; total_max+=mx
            if total_max==0: continue
            pct_total=(total_obt*Decimal("100")/total_max).quantize(Decimal("0.01"))
            band=scale.grade_for(pct_total)
            if all_pass and band is not None and band.grade=="F":
                band=scale.bands.filter(grade="D").first() or band
            res,_=StudentResult.objects.update_or_create(tenant=self.tenant,exam=self,student=student,defaults={"section":student.section,"total_obtained":total_obt,"total_max":total_max,"percentage":pct_total,"overall_grade":band.grade if band else "","gpa":band.gpa if band else Decimal("0.00"),"passed":all_pass,"subjects_detail":detail})
            results.append(res)
        # Rank within section for this exam (competition ranking by percentage)
        from collections import defaultdict
        groups=defaultdict(list)
        for r in StudentResult.objects.filter(tenant=self.tenant,exam=self): groups[r.section_id].append(r)
        for rs in groups.values():
            for r in rs:
                r.rank=1+sum(1 for o in rs if o.percentage>r.percentage); r.save(update_fields=["rank"])
        return results
class ExamSubject(TenantOwned):
    """One subject paper of an exam for one section (assessment component)."""
    exam=models.ForeignKey(Exam,on_delete=models.CASCADE,related_name="subjects")
    subject=models.ForeignKey(Subject,on_delete=models.CASCADE,related_name="exam_subjects")
    section=models.ForeignKey(Section,on_delete=models.CASCADE,related_name="exam_subjects")
    max_marks=models.DecimalField(max_digits=6,decimal_places=2,default=Decimal("100"))
    pass_marks=models.DecimalField(max_digits=6,decimal_places=2,default=Decimal("40"))
    exam_date=models.DateField(null=True,blank=True)
    class Meta: unique_together=("tenant","exam","subject","section")
    def __str__(self): return f"{self.exam} - {self.subject}"
class Mark(TenantOwned):
    exam_subject=models.ForeignKey(ExamSubject,on_delete=models.CASCADE,related_name="marks")
    student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="marks")
    marks_obtained=models.DecimalField(max_digits=6,decimal_places=2)
    class Meta: unique_together=("tenant","exam_subject","student")
    def clean(self):
        super().clean()
        if self.exam_subject_id:
            es=self.exam_subject
            if self.tenant_id and es.tenant_id!=self.tenant_id: raise ValidationError("Exam subject belongs to another tenant.")
            if self.marks_obtained is not None:
                if self.marks_obtained<0: raise ValidationError("Marks cannot be negative.")
                if self.marks_obtained>es.max_marks: raise ValidationError(f"Marks cannot exceed maximum marks ({es.max_marks}).")
        if self.student_id and self.tenant_id and self.student.tenant_id!=self.tenant_id: raise ValidationError("Student belongs to another tenant.")
    def save(self,*a,**k): self.full_clean(); super().save(*a,**k)
class StudentResult(TenantOwned):
    exam=models.ForeignKey(Exam,on_delete=models.CASCADE,related_name="results")
    student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="results")
    section=models.ForeignKey(Section,on_delete=models.SET_NULL,null=True,blank=True,related_name="results")
    total_obtained=models.DecimalField(max_digits=8,decimal_places=2,default=Decimal("0.00"))
    total_max=models.DecimalField(max_digits=8,decimal_places=2,default=Decimal("0.00"))
    percentage=models.DecimalField(max_digits=5,decimal_places=2,default=Decimal("0.00"))
    overall_grade=models.CharField(max_length=5,blank=True); gpa=models.DecimalField(max_digits=3,decimal_places=2,default=Decimal("0.00"))
    passed=models.BooleanField(default=False); rank=models.PositiveIntegerField(null=True,blank=True)
    status=models.CharField(max_length=12,choices=[("draft","Draft"),("approved","Approved"),("published","Published")],default="draft")
    subjects_detail=models.JSONField(default=list,blank=True)
    class Meta: unique_together=("tenant","exam","student"); ordering=["-percentage"]

# ---------------- Phase 4: LMS & Assignments ----------------
# Design note: Assignment hangs off CourseSpace (not subject+section directly) —
# the course space already binds subject + section + teacher, so assignments,
# quizzes and content all inherit the same audience from one place.
class CourseSpace(TenantOwned):
    subject=models.ForeignKey(Subject,on_delete=models.CASCADE,related_name="course_spaces")
    section=models.ForeignKey(Section,on_delete=models.CASCADE,related_name="course_spaces")
    teacher=models.ForeignKey(Staff,on_delete=models.SET_NULL,null=True,blank=True,related_name="course_spaces")
    title=models.CharField(max_length=160); description=models.TextField(blank=True)
    is_published=models.BooleanField(default=False)
    class Meta: ordering=["title"]
    def __str__(self): return self.title
class LearningModule(TenantOwned):
    course_space=models.ForeignKey(CourseSpace,on_delete=models.CASCADE,related_name="modules")
    title=models.CharField(max_length=160); order=models.PositiveIntegerField(default=1)
    class Meta: ordering=["order","id"]; unique_together=("tenant","course_space","order")
    def __str__(self): return self.title
class Lesson(TenantOwned):
    module=models.ForeignKey(LearningModule,on_delete=models.CASCADE,related_name="lessons")
    title=models.CharField(max_length=160); content=models.TextField(blank=True)
    resource_url=models.CharField(max_length=500,blank=True,help_text="URL string only - no file uploads")
    resource_type=models.CharField(max_length=12,choices=[("link","Link"),("video","Video"),("document","Document"),("other","Other")],default="link")
    order=models.PositiveIntegerField(default=1)
    class Meta: ordering=["order","id"]; unique_together=("tenant","module","order")
    def __str__(self): return self.title
class Assignment(TenantOwned):
    course_space=models.ForeignKey(CourseSpace,on_delete=models.CASCADE,related_name="assignments")
    title=models.CharField(max_length=160); instructions=models.TextField(blank=True)
    due_date=models.DateTimeField()
    max_marks=models.DecimalField(max_digits=6,decimal_places=2,default=Decimal("10"))
    created_by=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="assignments_created")
    class Meta: ordering=["due_date"]
    def __str__(self): return self.title
class Submission(TenantOwned):
    assignment=models.ForeignKey(Assignment,on_delete=models.CASCADE,related_name="submissions")
    student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="submissions")
    submission_text=models.TextField(blank=True); submission_url=models.CharField(max_length=500,blank=True)
    submitted_at=models.DateTimeField(default=timezone.now)
    is_late=models.BooleanField(default=False)
    status=models.CharField(max_length=10,choices=[("submitted","Submitted"),("graded","Graded")],default="submitted")
    marks_obtained=models.DecimalField(max_digits=6,decimal_places=2,null=True,blank=True)
    feedback=models.TextField(blank=True)
    graded_by=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="graded_submissions")
    graded_at=models.DateTimeField(null=True,blank=True)
    class Meta: unique_together=("tenant","assignment","student"); ordering=["-submitted_at"]
    def compute_is_late(self): return bool(self.submitted_at and self.assignment_id and self.submitted_at>self.assignment.due_date)
    def save(self,*a,**k):
        self.is_late=self.compute_is_late()
        super().save(*a,**k)
    def grade(self,marks,feedback,by_user):
        marks=Decimal(marks)
        if marks<0: raise ValidationError("Marks cannot be negative.")
        if marks>self.assignment.max_marks: raise ValidationError(f"Marks cannot exceed maximum marks ({self.assignment.max_marks}).")
        self.marks_obtained=marks; self.feedback=feedback or ""; self.graded_by=by_user if getattr(by_user,"is_authenticated",False) else None
        self.graded_at=timezone.now(); self.status="graded"; self.save()
        return self
class Quiz(TenantOwned):
    course_space=models.ForeignKey(CourseSpace,on_delete=models.CASCADE,related_name="quizzes")
    title=models.CharField(max_length=160); description=models.TextField(blank=True)
    class Meta: ordering=["id"]
    def __str__(self): return self.title
    @property
    def total_questions(self): return self.questions.count()
class QuizQuestion(TenantOwned):
    quiz=models.ForeignKey(Quiz,on_delete=models.CASCADE,related_name="questions")
    question_text=models.TextField()
    options=models.JSONField(default=list,help_text="List of option strings (typically 4)")
    correct_option=models.PositiveIntegerField(default=0,help_text="Index into options")
    order=models.PositiveIntegerField(default=1)
    class Meta: ordering=["order","id"]
    def clean(self):
        super().clean()
        if not isinstance(self.options,list) or len(self.options)<2: raise ValidationError("Question needs at least 2 options.")
        if self.correct_option is not None and self.correct_option>=len(self.options): raise ValidationError("correct_option is out of range for options.")
    def save(self,*a,**k): self.full_clean(); super().save(*a,**k)
class QuizAttempt(TenantOwned):
    quiz=models.ForeignKey(Quiz,on_delete=models.CASCADE,related_name="attempts")
    student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="quiz_attempts")
    answers=models.JSONField(default=dict,help_text='{"<question_id>": chosen_option_index}')
    score=models.PositiveIntegerField(default=0); total=models.PositiveIntegerField(default=0)
    percentage=models.DecimalField(max_digits=5,decimal_places=2,default=Decimal("0.00"))
    submitted_at=models.DateTimeField(auto_now_add=True)
    class Meta: ordering=["-submitted_at"]
    def compute_score(self):
        """Score answers server-side against stored correct options."""
        answers=self.answers if isinstance(self.answers,dict) else {}
        score=0; total=0
        for q in self.quiz.questions.all():
            total+=1
            try: chosen=int(answers.get(str(q.pk)))
            except (TypeError,ValueError): chosen=None
            if chosen is not None and chosen==q.correct_option: score+=1
        self.score=score; self.total=total
        self.percentage=(Decimal(score)*Decimal("100")/Decimal(total)).quantize(Decimal("0.01")) if total else Decimal("0.00")
        return self

# ---------------- Phase 5: Operations ----------------
# Design notes:
# - Route stops use a dedicated RouteStop model (ordered rows), not a JSON blob,
#   so stops can be validated, ordered and reused for allocation stop names.
# - Library late-return fine: FINE_PER_DAY (PKR) per calendar day past due_date,
#   computed server-side at return time and stored on the loan (Decimal).
# - Inventory quantity changes ONLY through StockMovement rows; an "adjustment"
#   movement sets the item quantity to the movement's quantity (absolute count
#   after a physical stock-take). Stock can never go negative.
FINE_PER_DAY=Decimal("10")  # PKR per day late on library loans

def _same_tenant(obj,tenant_id):
    return obj is not None and getattr(obj,"tenant_id",None)==tenant_id

class Vehicle(TenantOwned):
    registration=models.CharField(max_length=30)
    vehicle_type=models.CharField(max_length=12,choices=[("bus","Bus"),("van","Van"),("car","Car"),("rickshaw","Rickshaw"),("other","Other")],default="bus")
    capacity=models.PositiveIntegerField(default=40)
    driver_name=models.CharField(max_length=120,blank=True)
    driver_staff=models.ForeignKey(Staff,on_delete=models.SET_NULL,null=True,blank=True,related_name="vehicles_driven")
    class Meta: unique_together=("tenant","registration")
    def __str__(self): return f"{self.registration} ({self.vehicle_type}, cap {self.capacity})"
class TransportRoute(TenantOwned):
    name=models.CharField(max_length=120); description=models.TextField(blank=True)
    class Meta: unique_together=("tenant","name")
    def __str__(self): return self.name
class RouteStop(TenantOwned):
    route=models.ForeignKey(TransportRoute,on_delete=models.CASCADE,related_name="stops")
    name=models.CharField(max_length=120); order=models.PositiveIntegerField(default=1)
    class Meta: ordering=["order","id"]; unique_together=("tenant","route","order")
    def __str__(self): return f"{self.order}. {self.name}"
class TransportAllocation(TenantOwned):
    student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="transport_allocations")
    route=models.ForeignKey(TransportRoute,on_delete=models.CASCADE,related_name="allocations")
    vehicle=models.ForeignKey(Vehicle,on_delete=models.CASCADE,related_name="allocations")
    stop_name=models.CharField(max_length=120,blank=True,help_text="Name of the route stop where the student boards")
    class Meta: unique_together=("tenant","student")  # one transport allocation per student
    def clean(self):
        super().clean()
        if not self.tenant_id: return
        for field in ("student","route","vehicle"):
            obj=getattr(self,field,None)
            if obj is not None and not _same_tenant(obj,self.tenant_id): raise ValidationError(f"{field} belongs to another tenant.")
        if self.vehicle_id:
            others=TransportAllocation.objects.filter(tenant_id=self.tenant_id,vehicle_id=self.vehicle_id)
            if self.pk: others=others.exclude(pk=self.pk)
            if others.count()>=self.vehicle.capacity:
                raise ValidationError(f"Vehicle {self.vehicle.registration} is full (capacity {self.vehicle.capacity}); cannot allocate more students.")
    def save(self,*a,**k): self.full_clean(); super().save(*a,**k)

class LibraryItem(TenantOwned):
    title=models.CharField(max_length=200); author=models.CharField(max_length=120,blank=True)
    isbn=models.CharField(max_length=20,blank=True); category=models.CharField(max_length=60,blank=True)
    total_copies=models.PositiveIntegerField(default=1)
    class Meta: ordering=["title"]
    def __str__(self): return self.title
    @property
    def active_loans_count(self): return self.loans.filter(return_date__isnull=True).count()
    @property
    def copies_available(self): return self.total_copies-self.active_loans_count
class Loan(TenantOwned):
    item=models.ForeignKey(LibraryItem,on_delete=models.CASCADE,related_name="loans")
    student=models.ForeignKey(Student,on_delete=models.SET_NULL,null=True,blank=True,related_name="library_loans")
    staff=models.ForeignKey(Staff,on_delete=models.SET_NULL,null=True,blank=True,related_name="library_loans")
    issue_date=models.DateField(default=timezone.localdate); due_date=models.DateField()
    return_date=models.DateField(null=True,blank=True)
    fine_amount=models.DecimalField(max_digits=10,decimal_places=2,default=Decimal("0.00"))
    class Meta: ordering=["-issue_date","-id"]
    @property
    def borrower_name(self):
        if self.student_id: return self.student.full_name
        if self.staff_id: return self.staff.full_name
        return ""
    @property
    def status(self):
        if self.return_date: return "returned"
        if self.due_date and self.due_date<timezone.localdate(): return "overdue"
        return "issued"
    @property
    def is_overdue(self): return self.status=="overdue"
    @property
    def days_overdue(self):
        end=self.return_date or timezone.localdate()
        return max(0,(end-self.due_date).days) if self.due_date else 0
    @property
    def fine_due(self):
        """Fine owed right now: stored fine once returned, accrued fine while overdue."""
        if self.return_date: return self.fine_amount
        return (FINE_PER_DAY*Decimal(self.days_overdue)).quantize(Decimal("0.01"))
    def clean(self):
        super().clean()
        if bool(self.student_id)==bool(self.staff_id):
            raise ValidationError("A loan needs exactly one borrower: a student or a staff member.")
        if self.due_date and self.issue_date and self.due_date<self.issue_date:
            raise ValidationError("Due date cannot be before the issue date.")
        if not self.tenant_id: return
        for field in ("item","student","staff"):
            obj=getattr(self,field,None)
            if obj is not None and not _same_tenant(obj,self.tenant_id): raise ValidationError(f"{field} belongs to another tenant.")
        if self.pk is None and self.item_id and self.item.copies_available<=0:
            raise ValidationError(f"No copies of '{self.item.title}' are available to issue.")
    def save(self,*a,**k): self.full_clean(); super().save(*a,**k)
    def return_book(self,on_date=None):
        if self.return_date: raise ValidationError("This loan has already been returned.")
        self.return_date=on_date or timezone.localdate()
        days_late=max(0,(self.return_date-self.due_date).days)
        self.fine_amount=(FINE_PER_DAY*Decimal(days_late)).quantize(Decimal("0.01"))
        self.save()
        return self

class InventoryItem(TenantOwned):
    name=models.CharField(max_length=120); category=models.CharField(max_length=60,blank=True)
    quantity=models.PositiveIntegerField(default=0,help_text="Changed only via stock movements")
    unit=models.CharField(max_length=20,default="pcs")
    low_stock_threshold=models.PositiveIntegerField(default=5)
    class Meta: unique_together=("tenant","name"); ordering=["name"]
    def __str__(self): return self.name
    @property
    def is_low_stock(self): return self.quantity<=self.low_stock_threshold
class StockMovement(TenantOwned):
    item=models.ForeignKey(InventoryItem,on_delete=models.CASCADE,related_name="movements")
    movement_type=models.CharField(max_length=12,choices=[("in","Stock In"),("out","Stock Out"),("adjustment","Adjustment (set count)")])
    quantity=models.PositiveIntegerField()
    reason=models.CharField(max_length=200,blank=True)
    created_by=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="stock_movements")
    class Meta: ordering=["-created_at","-id"]
    def clean(self):
        super().clean()
        if self.item_id and self.tenant_id and not _same_tenant(self.item,self.tenant_id):
            raise ValidationError("Item belongs to another tenant.")
        if self.movement_type=="out" and self.item_id and self.quantity is not None and self.quantity>self.item.quantity:
            raise ValidationError(f"Insufficient stock: only {self.item.quantity} {self.item.unit} of '{self.item.name}' available.")
    def save(self,*a,**k):
        is_new=self.pk is None
        self.full_clean()
        super().save(*a,**k)
        if is_new:
            item=self.item
            if self.movement_type=="in": item.quantity+=self.quantity
            elif self.movement_type=="out": item.quantity-=self.quantity
            else: item.quantity=self.quantity  # adjustment = absolute count after stock-take
            item.save(update_fields=["quantity"])

class Hostel(TenantOwned):
    name=models.CharField(max_length=120)
    gender=models.CharField(max_length=8,choices=[("boys","Boys"),("girls","Girls"),("mixed","Mixed")],default="mixed")
    class Meta: unique_together=("tenant","name")
    def __str__(self): return self.name
class HostelRoom(TenantOwned):
    hostel=models.ForeignKey(Hostel,on_delete=models.CASCADE,related_name="rooms")
    room_number=models.CharField(max_length=20); capacity=models.PositiveIntegerField(default=4)
    class Meta: unique_together=("tenant","hostel","room_number"); ordering=["room_number"]
    @property
    def occupancy(self): return self.allocations.filter(check_out__isnull=True).count()
    @property
    def available_beds(self): return self.capacity-self.occupancy
class RoomAllocation(TenantOwned):
    room=models.ForeignKey(HostelRoom,on_delete=models.CASCADE,related_name="allocations")
    student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="hostel_allocations")
    check_in=models.DateField(default=timezone.localdate); check_out=models.DateField(null=True,blank=True)
    class Meta: ordering=["-check_in","-id"]
    @property
    def is_active(self): return self.check_out is None
    def clean(self):
        super().clean()
        if self.check_out and self.check_in and self.check_out<self.check_in:
            raise ValidationError("Check-out cannot be before check-in.")
        if not self.tenant_id: return
        for field in ("room","student"):
            obj=getattr(self,field,None)
            if obj is not None and not _same_tenant(obj,self.tenant_id): raise ValidationError(f"{field} belongs to another tenant.")
        if self.check_out is None:
            if self.room_id:
                others=RoomAllocation.objects.filter(tenant_id=self.tenant_id,room_id=self.room_id,check_out__isnull=True)
                if self.pk: others=others.exclude(pk=self.pk)
                if others.count()>=self.room.capacity:
                    raise ValidationError(f"Room {self.room.room_number} is full (capacity {self.room.capacity}).")
            if self.student_id:
                mine=RoomAllocation.objects.filter(tenant_id=self.tenant_id,student_id=self.student_id,check_out__isnull=True)
                if self.pk: mine=mine.exclude(pk=self.pk)
                if mine.exists(): raise ValidationError("Student already has an active hostel room allocation.")
    def save(self,*a,**k): self.full_clean(); super().save(*a,**k)

class CertificateTemplate(TenantOwned):
    name=models.CharField(max_length=120)
    cert_type=models.CharField(max_length=12,choices=[("leaving","School Leaving"),("character","Character"),("merit","Merit"),("other","Other")],default="other")
    body_template=models.TextField(blank=True,help_text="Optional template text with {student_name} / {serial_number} placeholders")
    class Meta: unique_together=("tenant","name")
    def __str__(self): return self.name
class IssuedCertificate(TenantOwned):
    template=models.ForeignKey(CertificateTemplate,on_delete=models.CASCADE,related_name="issued")
    student=models.ForeignKey(Student,on_delete=models.CASCADE,related_name="certificates")
    serial_number=models.CharField(max_length=40,blank=True,help_text="Auto-generated, unique per tenant")
    issue_date=models.DateField(default=timezone.localdate)
    verification_code=models.CharField(max_length=40,unique=True,blank=True,help_text="Random code used by the verify endpoint")
    status=models.CharField(max_length=10,choices=[("issued","Issued"),("revoked","Revoked")],default="issued")
    class Meta: unique_together=("tenant","serial_number"); ordering=["-issue_date","-id"]
    @property
    def is_valid(self): return self.status=="issued"
    def save(self,*a,**k):
        if not self.verification_code: self.verification_code=uuid.uuid4().hex[:16].upper()
        if not self.serial_number and self.tenant_id:
            n=IssuedCertificate.objects.filter(tenant_id=self.tenant_id).count()+1
            candidate=f"CERT-{self.tenant_id}-{n:05d}"
            while IssuedCertificate.objects.filter(tenant_id=self.tenant_id,serial_number=candidate).exists():
                n+=1; candidate=f"CERT-{self.tenant_id}-{n:05d}"
            self.serial_number=candidate
        super().save(*a,**k)
    def __str__(self): return f"{self.serial_number} — {self.student}"

# ---------------- Phase 6: Governed Local AI Platform ----------------
# This is deliberately NOT an LLM integration. The local engine below uses
# deterministic keyword intent matching plus tenant-scoped statistics/rules.
# No question, record, or prompt is sent to an external AI provider.
class AIQueryLog(TenantOwned):
    user=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="ai_queries")
    role=models.CharField(max_length=20,blank=True)
    question=models.TextField()
    intent=models.CharField(max_length=40,default="unsupported")
    status=models.CharField(max_length=12,choices=[("answered","Answered"),("unsupported","Unsupported"),("denied","Denied")],default="answered")
    sources=models.JSONField(default=list,blank=True)
    response_summary=models.TextField(blank=True)
    class Meta: ordering=["-created_at","-id"]
    def __str__(self): return f"{self.intent} ({self.status})"

# ---------------- Phase 7: Integrations & Mobile Readiness ----------------
# Configuration and queueing ONLY. This project has no provider account and
# dispatch never sends a real email, SMS or WhatsApp message.
INTEGRATION_CHANNELS=[("email","Email"),("sms","SMS"),("whatsapp","WhatsApp")]
MESSAGE_TEMPLATES=[("fee_reminder","Fee Reminder"),("attendance_alert","Attendance Alert"),("result_published","Result Published")]
class IntegrationConfig(TenantOwned):
    channel=models.CharField(max_length=12,choices=INTEGRATION_CHANNELS)
    provider_name=models.CharField(max_length=80,blank=True)
    is_enabled=models.BooleanField(default=False)
    config=models.JSONField(default=dict,blank=True,help_text="Provider configuration. Secret values are masked by the API serializer.")
    class Meta: unique_together=("tenant","channel"); ordering=["channel"]
    def __str__(self): return f"{self.get_channel_display()} via {self.provider_name or 'unconfigured'}"
class OutboundMessage(TenantOwned):
    channel=models.CharField(max_length=12,choices=INTEGRATION_CHANNELS)
    recipient=models.CharField(max_length=200)
    template=models.CharField(max_length=30,choices=MESSAGE_TEMPLATES)
    subject=models.CharField(max_length=200,blank=True)
    body=models.TextField()
    student=models.ForeignKey(Student,on_delete=models.SET_NULL,null=True,blank=True,related_name="outbound_messages")
    status=models.CharField(max_length=20,choices=[("queued","Queued"),("stubbed_not_sent","Stubbed — Not Sent")],default="queued")
    stub_note=models.CharField(max_length=255,blank=True,help_text="Honest delivery state for the local stub")
    dispatched_at=models.DateTimeField(null=True,blank=True)
    class Meta: ordering=["-created_at","-id"]
    def mark_stubbed(self):
        if self.status!="queued": raise ValidationError("Only a queued message can be dispatched through the stub.")
        self.status="stubbed_not_sent"; self.dispatched_at=timezone.now(); self.stub_note="Local integration stub only — no provider was contacted and nothing was sent."
        self.save(update_fields=["status","dispatched_at","stub_note"])
        return self
class Event(TenantOwned):
    title=models.CharField(max_length=200)
    starts_at=models.DateTimeField(); ends_at=models.DateTimeField()
    attendees=models.TextField(blank=True,help_text="Free-text attendee names or groups")
    location=models.CharField(max_length=200,blank=True); description=models.TextField(blank=True)
    class Meta: ordering=["starts_at","id"]
    def clean(self):
        super().clean()
        if self.starts_at and self.ends_at and self.ends_at<=self.starts_at: raise ValidationError("Event end must be after its start.")
    def save(self,*a,**k): self.full_clean(); super().save(*a,**k)
    def __str__(self): return self.title
class QRAttendanceSession(TenantOwned):
    section=models.ForeignKey(Section,on_delete=models.CASCADE,related_name="qr_attendance_sessions")
    date=models.DateField(default=timezone.localdate)
    token=models.CharField(max_length=64,unique=True,blank=True,help_text="Random check-in token; shown as a QR payload by a client app")
    created_by=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="qr_attendance_sessions")
    class Meta: unique_together=("tenant","section","date"); ordering=["-date","-id"]
    def save(self,*a,**k):
        if not self.token: self.token=uuid.uuid4().hex
        super().save(*a,**k)
    def __str__(self): return f"QR attendance {self.section} on {self.date}"

# ---------------- Role visibility matrix (Super Head control) ----------------
# Platform-level (not tenant-owned): the Super Head decides which role sees
# which module. Rows here override the code defaults in core/visibility.py.
class RoleVisibility(models.Model):
    role=models.CharField(max_length=20,choices=ROLES)
    module=models.CharField(max_length=40)
    level=models.CharField(max_length=8,choices=[("full","Full use"),("view","View only"),("none","Not visible")],default="none")
    updated_at=models.DateTimeField(auto_now=True)
    class Meta: unique_together=("role","module"); ordering=["role","module"]
    def __str__(self): return f"{self.role} / {self.module} = {self.level}"


# ---------------- Subscriptions (Super Head / Ali) ----------------
class Subscription(TenantOwned):
    """One institution's EduCore subscription period, managed by Super Head."""
    plan_name=models.CharField(max_length=80,default="Professional")
    start_date=models.DateField(); end_date=models.DateField()
    amount=models.DecimalField(max_digits=12,decimal_places=2,default=Decimal("0.00"))
    currency=models.CharField(max_length=3,default="PKR")
    contact_email=models.EmailField(blank=True,help_text="Institution email for expiry reminders")
    notes=models.TextField(blank=True)
    class Meta: ordering=["end_date","id"]
    def __str__(self): return f"{self.tenant.name} — {self.plan_name} till {self.end_date}"
    @property
    def days_remaining(self):
        return (self.end_date-timezone.localdate()).days
    @property
    def status(self):
        d=self.days_remaining
        if d<0: return "expired"
        if d<=7: return "expiring_soon"
        return "active"
    @property
    def status_label(self):
        return {"active":"Active","expiring_soon":"Expiring Soon","expired":"Expired"}[self.status]
    def clean(self):
        super().clean()
        if self.start_date and self.end_date and self.end_date<self.start_date:
            raise ValidationError("Subscription end date cannot be before the start date.")
        if self.amount is not None and self.amount<0:
            raise ValidationError("Subscription amount cannot be negative.")

class SubscriptionReminder(TenantOwned):
    """Expiry reminder record. Honest state: 'queued' until a real email
    provider is configured and the mail actually goes out ('sent')."""
    subscription=models.ForeignKey(Subscription,on_delete=models.CASCADE,related_name="reminders")
    kind=models.CharField(max_length=24,choices=[("manual","Manual"),("auto_day_before","Auto — 1 day before expiry"),("auto_expiry_day","Auto — expiry day")],default="manual")
    recipient=models.EmailField(blank=True)
    subject=models.CharField(max_length=200); body=models.TextField()
    status=models.CharField(max_length=10,choices=[("queued","Queued"),("sent","Sent"),("failed","Failed")],default="queued")
    provider_note=models.CharField(max_length=255,blank=True)
    scheduled_for=models.DateField(default=timezone.localdate)
    sent_at=models.DateTimeField(null=True,blank=True)
    created_by=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="subscription_reminders")
    dedupe_key=models.CharField(max_length=80,unique=True,null=True,blank=True)
    class Meta: ordering=["-created_at","-id"]
    def __str__(self): return f"Reminder {self.kind} for {self.subscription} ({self.status})"
