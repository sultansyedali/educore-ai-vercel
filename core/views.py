from django.shortcuts import render
from django.utils import timezone
from django.db.models import Sum, Count, Q
from rest_framework import viewsets, status
from rest_framework.decorators import api_view, permission_classes, action, throttle_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from django.contrib.auth import authenticate, login
from decimal import Decimal
from . import models as m, serializers as sz

def is_super_head(user):
    return user.is_authenticated and m.Membership.objects.filter(user=user,role="super_head").exists()

def get_tenant(request):
    """Resolve tenant ONLY from authenticated user's memberships.
    Optional X-Tenant-Slug / ?tenant= may select among memberships, never create access.
    Exception: the Super Head (platform level) may select any institution by slug."""
    if not request.user.is_authenticated: return None
    memberships=m.Membership.objects.filter(user=request.user).select_related("tenant")
    slug=request.headers.get("X-Tenant-Slug") or request.query_params.get("tenant") if hasattr(request,"query_params") else None
    if slug:
        for mem in memberships:
            if mem.tenant.slug==slug: return mem.tenant
        if is_super_head(request.user):
            return m.Tenant.objects.filter(slug=slug).first()
        return None
    return memberships.first().tenant if memberships.exists() else None

def get_role(request,tenant):
    if is_super_head(request.user): return "super_head"
    mem=m.Membership.objects.filter(user=request.user,tenant=tenant).first(); return mem.role if mem else None

def guardian_children(request,tenant):
    """Students linked to the logged-in guardian account (empty if unlinked)."""
    if tenant is None or not request.user.is_authenticated: return m.Student.objects.none()
    guardian=m.Guardian.objects.filter(tenant=tenant,user=request.user,is_deleted=False).first()
    if guardian is None: return m.Student.objects.none()
    return m.Student.objects.filter(tenant=tenant,is_deleted=False,guardian_links__guardian=guardian).distinct()

def teacher_staff(request,tenant):
    if tenant is None or not request.user.is_authenticated: return None
    return m.Staff.objects.filter(tenant=tenant,user=request.user,is_deleted=False).first()

def teacher_section_ids(request,tenant):
    staff=teacher_staff(request,tenant)
    if staff is None: return []
    from django.db.models import Q as _Q
    slot_sections=m.TimetableSlot.objects.filter(tenant=tenant,teacher=staff,is_deleted=False).values_list("section_id",flat=True)
    course_sections=m.CourseSpace.objects.filter(tenant=tenant,teacher=staff,is_deleted=False).values_list("section_id",flat=True)
    return sorted(set(slot_sections)|set(course_sections))

WRITE_ROLES={"owner","admin","principal"}
class TenantViewSet(viewsets.ModelViewSet):
    permission_classes=[IsAuthenticated]
    def get_tenant(self): return get_tenant(self.request)
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t)
        if any(f.name=="is_deleted" for f in self.queryset.model._meta.fields): qs=qs.filter(is_deleted=False)
        return qs
    def perform_create(self,serializer):
        t=self.get_tenant()
        obj=serializer.save(tenant=t); m.AuditEvent.log(t,self.request.user,"create",obj)
    def check_role(self):
        role=get_role(self.request,self.get_tenant())
        if role=="super_head": return True
        # Visibility matrix: a module set to "none" for this role is fully denied.
        module=getattr(self,"matrix_module",None)
        if module:
            from .visibility import level_for
            if level_for(role,module)=="none": return False
            if self.request.method not in ("GET","HEAD","OPTIONS") and level_for(role,module)!="full":
                # View-only roles cannot write (matrix is authoritative), except
                # narrow documented exceptions (teacher library loans, principal
                # payroll approval).
                if role not in getattr(self,"matrix_write_exceptions",set()): return False
        # Read: any member. Write: restricted per viewset
        if self.request.method in ("GET","HEAD","OPTIONS"): return True
        allowed=getattr(self,"write_roles",WRITE_ROLES)
        return role in allowed
    def initial(self,request,*a,**k):
        super().initial(request,*a,**k)
        if not self.check_role():
            from rest_framework.exceptions import PermissionDenied; raise PermissionDenied("Your role cannot perform this action.")

class CampusViewSet(TenantViewSet): queryset=m.Campus.objects.all(); serializer_class=sz.CampusSerializer; search_fields=["name","city"]
class AcademicYearViewSet(TenantViewSet): queryset=m.AcademicYear.objects.all(); serializer_class=sz.AcademicYearSerializer
class GradeLevelViewSet(TenantViewSet): queryset=m.GradeLevel.objects.all(); serializer_class=sz.GradeLevelSerializer; search_fields=["name"]
class SectionViewSet(TenantViewSet): queryset=m.Section.objects.all(); serializer_class=sz.SectionSerializer
class SubjectViewSet(TenantViewSet): queryset=m.Subject.objects.all(); serializer_class=sz.SubjectSerializer; search_fields=["name","code"]
class StaffViewSet(TenantViewSet): queryset=m.Staff.objects.all(); serializer_class=sz.StaffSerializer; search_fields=["full_name"]; write_roles={"owner","admin","principal"}
class StudentViewSet(TenantViewSet):
    queryset=m.Student.objects.all(); serializer_class=sz.StudentSerializer; search_fields=["full_name","admission_no"]; write_roles={"owner","admin","principal","teacher"}; matrix_module="students"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(pk=stu.pk) if stu else qs.none()
        if role=="guardian": return guardian_children(self.request,t)
        if role=="teacher": return qs.filter(section_id__in=teacher_section_ids(self.request,t))
        return qs
    def perform_create(self,serializer):
        t=self.get_tenant()
        if t.plan and m.Student.objects.filter(tenant=t,status="active").count()>=t.plan.max_students:
            from rest_framework.exceptions import ValidationError; raise ValidationError("Plan student limit reached.")
        super().perform_create(serializer)
class GuardianViewSet(TenantViewSet): queryset=m.Guardian.objects.all(); serializer_class=sz.GuardianSerializer; search_fields=["full_name"]
class GuardianStudentLinkViewSet(TenantViewSet): queryset=m.GuardianStudentLink.objects.all(); serializer_class=sz.GuardianStudentLinkSerializer
class AdmissionViewSet(TenantViewSet):
    queryset=m.AdmissionApplication.objects.all(); serializer_class=sz.AdmissionApplicationSerializer; search_fields=["applicant_name"]; write_roles={"owner","admin","principal"}; matrix_module="admissions"
    @action(detail=True,methods=["post"])
    def convert(self,request,pk=None):
        app=self.get_object()
        try: student=app.convert(admission_no=request.data.get("admission_no"))
        except Exception as e: return Response({"detail":str(e)},status=400)
        m.AuditEvent.log(app.tenant,request.user,"admission.convert",student)
        return Response({"student_id":student.pk,"admission_no":student.admission_no,"status":app.status},status=200)
class AttendanceSessionViewSet(TenantViewSet): queryset=m.AttendanceSession.objects.all(); serializer_class=sz.AttendanceSessionSerializer; write_roles={"owner","admin","principal","teacher"}; matrix_module="attendance"
class AttendanceRecordViewSet(TenantViewSet):
    queryset=m.AttendanceRecord.objects.all(); serializer_class=sz.AttendanceRecordSerializer; write_roles={"owner","admin","principal","teacher"}; matrix_module="attendance"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(student=stu) if stu else qs.none()
        if role=="guardian": return qs.filter(student__in=guardian_children(self.request,t))
        if role=="teacher": return qs.filter(session__section_id__in=teacher_section_ids(self.request,t))
        return qs
    def perform_update(self,serializer):
        # Correction requires a reason when status changes
        if "status" in serializer.validated_data and serializer.instance.status!=serializer.validated_data["status"] and not serializer.validated_data.get("correction_reason",serializer.instance.correction_reason):
            from rest_framework.exceptions import ValidationError; raise ValidationError({"correction_reason":"Required when correcting attendance status."})
        super().perform_update(serializer)
class FeeStructureViewSet(TenantViewSet): queryset=m.FeeStructure.objects.all(); serializer_class=sz.FeeStructureSerializer; write_roles={"owner","admin","accountant"}; matrix_module="fees"
class FeeItemViewSet(TenantViewSet): queryset=m.FeeItem.objects.all(); serializer_class=sz.FeeItemSerializer; write_roles={"owner","admin","accountant"}; matrix_module="fees"
class InvoiceViewSet(TenantViewSet):
    queryset=m.Invoice.objects.prefetch_related("lines","payments"); serializer_class=sz.InvoiceSerializer; write_roles={"owner","admin","accountant"}; matrix_module="fees"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(student=stu) if stu else qs.none()
        if role=="guardian": return qs.filter(student__in=guardian_children(self.request,t))
        return qs
class InvoiceLineViewSet(TenantViewSet): queryset=m.InvoiceLine.objects.all(); serializer_class=sz.InvoiceLineSerializer; write_roles={"owner","admin","accountant"}; matrix_module="fees"
class PaymentViewSet(TenantViewSet):
    queryset=m.Payment.objects.all(); serializer_class=sz.PaymentSerializer; write_roles={"owner","admin","accountant"}; matrix_module="fees"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(invoice__student=stu) if stu else qs.none()
        if role=="guardian": return qs.filter(invoice__student__in=guardian_children(self.request,t))
        return qs
    def perform_create(self,serializer):
        t=self.get_tenant(); inv=serializer.validated_data["invoice"]
        if inv.tenant_id!=t.id:
            from rest_framework.exceptions import ValidationError; raise ValidationError("Invoice belongs to another tenant.")
        super().perform_create(serializer)
class ReceiptViewSet(TenantViewSet):
    queryset=m.Receipt.objects.all(); serializer_class=sz.ReceiptSerializer; write_roles={"owner","admin","accountant"}; matrix_module="fees"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(payment__invoice__student=stu) if stu else qs.none()
        if role=="guardian": return qs.filter(payment__invoice__student__in=guardian_children(self.request,t))
        return qs
class AnnouncementViewSet(TenantViewSet): queryset=m.Announcement.objects.all(); serializer_class=sz.AnnouncementSerializer; search_fields=["title"]; write_roles={"owner","admin","principal","director","teacher"}; matrix_module="announcements"
# --- Timetable ---
class RoomViewSet(TenantViewSet): queryset=m.Room.objects.all(); serializer_class=sz.RoomSerializer; search_fields=["name","code"]
class TeacherAvailabilityViewSet(TenantViewSet): queryset=m.TeacherAvailability.objects.all(); serializer_class=sz.TeacherAvailabilitySerializer; write_roles={"owner","admin","principal","teacher"}
class TimetableSlotViewSet(TenantViewSet):
    queryset=m.TimetableSlot.objects.select_related("section","subject","teacher","room").all(); serializer_class=sz.TimetableSlotSerializer; write_roles={"owner","admin","principal"}; matrix_module="timetable"
    def perform_create(self,serializer):
        t=self.get_tenant()
        for field in ("section","subject","teacher","room"):
            obj=serializer.validated_data.get(field)
            if obj is not None and getattr(obj,"tenant_id",None)!=t.id:
                from rest_framework.exceptions import ValidationError; raise ValidationError(f"{field} belongs to another tenant.")
        super().perform_create(serializer)
class SalaryComponentViewSet(TenantViewSet): queryset=m.SalaryComponent.objects.all(); serializer_class=sz.SalaryComponentSerializer; write_roles={"owner","admin","accountant"}; matrix_module="payroll"
class StaffSalaryViewSet(TenantViewSet): queryset=m.StaffSalary.objects.all(); serializer_class=sz.StaffSalarySerializer; write_roles={"owner","admin","accountant"}; matrix_module="payroll"
class PayrollPeriodViewSet(TenantViewSet):
    queryset=m.PayrollPeriod.objects.all(); serializer_class=sz.PayrollPeriodSerializer; write_roles={"owner","admin","accountant","principal"}; matrix_module="payroll"; matrix_write_exceptions={"principal"}
    @action(detail=True,methods=["post"])
    def generate(self,request,pk=None):
        period=self.get_object(); slips=period.generate_payslips()
        m.AuditEvent.log(period.tenant,request.user,"payroll.generate",period)
        return Response({"period_id":period.pk,"payslips_created":len(slips),"status":period.status})
    @action(detail=True,methods=["post"])
    def approve(self,request,pk=None):
        period=self.get_object()
        if period.status!="draft": return Response({"detail":"Only a draft period can be approved."},status=400)
        period.status="approved"; period.save(update_fields=["status"])
        m.AuditEvent.log(period.tenant,request.user,"payroll.approve",period)
        return Response({"period_id":period.pk,"status":period.status})
class PayslipViewSet(TenantViewSet):
    queryset=m.Payslip.objects.select_related("staff","period").all(); serializer_class=sz.PayslipSerializer; write_roles=set(); matrix_module="payroll"  # payslips are system-generated only
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="teacher":
            staff=teacher_staff(self.request,t)
            return qs.filter(staff=staff) if staff else qs.none()
        return qs

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def timetable_by_section(request,section_id):
    t=get_tenant(request)
    if t is None: return Response({"detail":"No tenant membership."},status=403)
    section=m.Section.objects.filter(tenant=t,pk=section_id).select_related("grade").first()
    if section is None: return Response({"detail":"Not found."},status=404)
    slots=m.TimetableSlot.objects.filter(tenant=t,section=section).select_related("subject","teacher","room")
    grid={str(d):[] for d in range(7)}
    for slot in slots: grid[str(slot.weekday)].append(sz.TimetableSlotSerializer(slot).data)
    return Response({"section_id":section.pk,"grade":section.grade.name,"section":section.name,"grid":grid,"slots":sz.TimetableSlotSerializer(slots,many=True).data})
# --- Phase 3: Exams & Results ---
class GradeScaleViewSet(TenantViewSet): queryset=m.GradeScale.objects.prefetch_related("bands"); serializer_class=sz.GradeScaleSerializer; write_roles={"owner","admin","principal"}
class GradeBandViewSet(TenantViewSet): queryset=m.GradeBand.objects.all(); serializer_class=sz.GradeBandSerializer; write_roles={"owner","admin","principal"}
class ExamViewSet(TenantViewSet):
    queryset=m.Exam.objects.all(); serializer_class=sz.ExamSerializer; search_fields=["name"]; write_roles={"owner","admin","principal","teacher"}; matrix_module="exams"
    def _require_result_manager(self):
        role=get_role(self.request,self.get_tenant())
        if role not in ("owner","admin","principal","super_head"):
            from rest_framework.exceptions import PermissionDenied; raise PermissionDenied("Only Owner/Admin/Principal can approve or publish results.")
    @action(detail=True,methods=["post"],url_path="compute-results")
    def compute_results(self,request,pk=None):
        exam=self.get_object()
        try: results=exam.compute_results()
        except Exception as e: return Response({"detail":str(e)},status=400)
        m.AuditEvent.log(exam.tenant,request.user,"exam.compute_results",exam)
        return Response({"exam_id":exam.pk,"results_computed":len(results),"status":"draft"})
    @action(detail=True,methods=["post"],url_path="approve-results")
    def approve_results(self,request,pk=None):
        self._require_result_manager(); exam=self.get_object()
        n=m.StudentResult.objects.filter(tenant=exam.tenant,exam=exam,status="draft").update(status="approved")
        m.AuditEvent.log(exam.tenant,request.user,"exam.approve_results",exam)
        return Response({"exam_id":exam.pk,"results_approved":n,"status":"approved"})
    @action(detail=True,methods=["post"],url_path="publish-results")
    def publish_results(self,request,pk=None):
        self._require_result_manager(); exam=self.get_object()
        qs=m.StudentResult.objects.filter(tenant=exam.tenant,exam=exam,status="approved")
        if not qs.exists(): return Response({"detail":"No approved results to publish. Approve results first."},status=400)
        n=qs.update(status="published")
        if exam.status!="published": exam.status="published"; exam.save(update_fields=["status"])
        m.AuditEvent.log(exam.tenant,request.user,"exam.publish_results",exam)
        return Response({"exam_id":exam.pk,"results_published":n,"status":"published"})
class ExamSubjectViewSet(TenantViewSet):
    queryset=m.ExamSubject.objects.select_related("exam","subject","section").all(); serializer_class=sz.ExamSubjectSerializer; write_roles={"owner","admin","principal","teacher"}
    def perform_create(self,serializer):
        t=self.get_tenant()
        for field in ("exam","subject","section"):
            obj=serializer.validated_data.get(field)
            if obj is not None and getattr(obj,"tenant_id",None)!=t.id:
                from rest_framework.exceptions import ValidationError; raise ValidationError(f"{field} belongs to another tenant.")
        super().perform_create(serializer)
class MarkViewSet(TenantViewSet):
    queryset=m.Mark.objects.select_related("exam_subject","student").all(); serializer_class=sz.MarkSerializer; write_roles={"owner","admin","principal","teacher"}; matrix_module="exams"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(student=stu) if stu else qs.none()
        if role=="guardian": return qs.filter(student__in=guardian_children(self.request,t))
        if role=="teacher": return qs.filter(exam_subject__section_id__in=teacher_section_ids(self.request,t))
        return qs
    def perform_create(self,serializer):
        t=self.get_tenant()
        for field in ("exam_subject","student"):
            obj=serializer.validated_data.get(field)
            if obj is not None and getattr(obj,"tenant_id",None)!=t.id:
                from rest_framework.exceptions import ValidationError; raise ValidationError(f"{field} belongs to another tenant.")
        super().perform_create(serializer)
class StudentResultViewSet(TenantViewSet):
    queryset=m.StudentResult.objects.select_related("exam","student","section").all(); serializer_class=sz.StudentResultSerializer; write_roles=set(); matrix_module="exams"  # results are system-generated only
    def get_queryset(self):
        qs=super().get_queryset()
        t=self.get_tenant(); role=get_role(self.request,t)
        if role=="student":
            qs=qs.filter(status="published")
            stu=own_student(self.request,t)
            # Linked student accounts only ever see their own results.
            return qs.filter(student=stu) if stu else qs
        if role=="guardian":
            return qs.filter(status="published",student__in=guardian_children(self.request,t))
        if role=="teacher":
            return qs.filter(section_id__in=teacher_section_ids(self.request,t))
        return qs
    @action(detail=False,methods=["get"],url_path="report-card")
    def report_card(self,request):
        t=self.get_tenant()
        if t is None: return Response({"detail":"No tenant membership."},status=403)
        student=m.Student.objects.filter(tenant=t,pk=request.query_params.get("student")).first()
        exam=m.Exam.objects.filter(tenant=t,pk=request.query_params.get("exam")).first()
        if student is None or exam is None: return Response({"detail":"Not found."},status=404)
        result=m.StudentResult.objects.filter(tenant=t,exam=exam,student=student).select_related("section").first()
        if result is None: return Response({"detail":"Result has not been computed yet."},status=404)
        role=get_role(request,t)
        if role=="student":
            stu=own_student(request,t)
            if stu is not None and stu.pk!=student.pk:
                return Response({"detail":"Not found."},status=404)
        if role=="guardian" and student.pk not in list(guardian_children(request,t).values_list("pk",flat=True)):
            return Response({"detail":"Not found."},status=404)
        if role in ("student","guardian") and result.status!="published":
            return Response({"detail":"Result is not published yet."},status=404)
        return Response({"student_id":student.pk,"student_name":student.full_name,"admission_no":student.admission_no,
            "exam_id":exam.pk,"exam_name":exam.name,"section":(f"{result.section.grade.name} {result.section.name}" if result.section else ""),
            "subjects":result.subjects_detail,"total_obtained":str(result.total_obtained),"total_max":str(result.total_max),
            "percentage":str(result.percentage),"overall_grade":result.overall_grade,"gpa":str(result.gpa),
            "passed":result.passed,"rank":result.rank,"status":result.status})

# --- Phase 4: LMS & Assignments ---
LMS_WRITE={"owner","admin","principal","teacher"}
def own_student(request,tenant):
    """The Student record linked to the logged-in user (Student.user), if any."""
    if tenant is None or not request.user.is_authenticated: return None
    return m.Student.objects.filter(tenant=tenant,user=request.user,is_deleted=False).first()
def visible_course_spaces(request,tenant):
    qs=m.CourseSpace.objects.filter(tenant=tenant,is_deleted=False).annotate(_modules_count=Count("modules",distinct=True),_lessons_count=Count("modules__lessons",distinct=True),_assignments_count=Count("assignments",distinct=True))
    role=get_role(request,tenant)
    if role=="student":
        stu=own_student(request,tenant)
        if stu is None or stu.section_id is None: return qs.none()
        return qs.filter(is_published=True,section_id=stu.section_id)
    if role=="guardian": return qs.filter(is_published=True)
    return qs
def _check_related_tenant(view,serializer,fields):
    t=view.get_tenant()
    for field in fields:
        obj=serializer.validated_data.get(field)
        if obj is not None and getattr(obj,"tenant_id",None)!=t.id:
            from rest_framework.exceptions import ValidationError; raise ValidationError(f"{field} belongs to another tenant.")
class CourseSpaceViewSet(TenantViewSet):
    queryset=m.CourseSpace.objects.select_related("subject","section","teacher").all(); serializer_class=sz.CourseSpaceSerializer; write_roles=LMS_WRITE; search_fields=["title"]; matrix_module="lms"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        return visible_course_spaces(self.request,t)
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("subject","section","teacher")); super().perform_create(serializer)
class LearningModuleViewSet(TenantViewSet):
    queryset=m.LearningModule.objects.select_related("course_space").all(); serializer_class=sz.LearningModuleSerializer; write_roles=LMS_WRITE
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        return self.queryset.filter(tenant=t,course_space__in=visible_course_spaces(self.request,t))
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("course_space",)); super().perform_create(serializer)
class LessonViewSet(TenantViewSet):
    queryset=m.Lesson.objects.select_related("module","module__course_space").all(); serializer_class=sz.LessonSerializer; write_roles=LMS_WRITE
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        return self.queryset.filter(tenant=t,module__course_space__in=visible_course_spaces(self.request,t))
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("module",)); super().perform_create(serializer)
class AssignmentViewSet(TenantViewSet):
    queryset=m.Assignment.objects.select_related("course_space").all(); serializer_class=sz.AssignmentSerializer; write_roles=LMS_WRITE; search_fields=["title"]; matrix_module="lms"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        return self.queryset.filter(tenant=t,course_space__in=visible_course_spaces(self.request,t)).annotate(_submission_count=Count("submissions",distinct=True),_graded_count=Count("submissions",filter=Q(submissions__status="graded"),distinct=True))
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("course_space",))
        t=self.get_tenant(); obj=serializer.save(tenant=t,created_by=self.request.user); m.AuditEvent.log(t,self.request.user,"create",obj)
class SubmissionViewSet(TenantViewSet):
    queryset=m.Submission.objects.select_related("assignment","student").all(); serializer_class=sz.SubmissionSerializer; matrix_module="lms"
    write_roles={"owner","admin","principal","teacher","student"}
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(student=stu) if stu else qs.none()
        if role=="guardian": return qs.none()
        return qs
    def create(self,request,*a,**k):
        t=self.get_tenant()
        if t is None: return Response({"detail":"No tenant membership."},status=403)
        role=get_role(request,t)
        assignment=m.Assignment.objects.filter(tenant=t,pk=request.data.get("assignment")).select_related("course_space").first()
        if assignment is None: return Response({"detail":"Assignment not found."},status=404)
        if role=="student":
            stu=own_student(request,t)
            if stu is None: return Response({"detail":"No student record is linked to this account."},status=403)
            req_student=request.data.get("student")
            if req_student is not None and str(req_student)!=str(stu.pk):
                return Response({"detail":"Students can only submit for their own record."},status=403)
            student=stu
            if assignment.course_space.section_id!=stu.section_id or not assignment.course_space.is_published:
                return Response({"detail":"Assignment not found."},status=404)
        else:
            student=m.Student.objects.filter(tenant=t,pk=request.data.get("student")).first()
            if student is None: return Response({"detail":"Student not found."},status=404)
            if assignment.course_space.section_id!=student.section_id:
                return Response({"detail":"Student is not in this assignment's section."},status=400)
        existing=m.Submission.objects.filter(tenant=t,assignment=assignment,student=student).first()
        if existing is not None:
            if existing.status=="graded":
                return Response({"detail":"This submission is already graded; resubmission is closed."},status=400)
            # Resubmission before grading updates the existing record (incl. late flag via save()).
            existing.submission_text=request.data.get("submission_text",existing.submission_text) or ""
            existing.submission_url=request.data.get("submission_url",existing.submission_url) or ""
            existing.submitted_at=timezone.now(); existing.save()
            m.AuditEvent.log(t,request.user,"submission.resubmit",existing)
            return Response(sz.SubmissionSerializer(existing).data,status=200)
        sub=m.Submission.objects.create(tenant=t,assignment=assignment,student=student,
            submission_text=request.data.get("submission_text","") or "",submission_url=request.data.get("submission_url","") or "")
        m.AuditEvent.log(t,request.user,"submission.create",sub)
        return Response(sz.SubmissionSerializer(sub).data,status=201)
    @action(detail=True,methods=["post"])
    def grade(self,request,pk=None):
        t=self.get_tenant(); role=get_role(request,t)
        if role not in LMS_WRITE:
            return Response({"detail":"Only teachers and school managers can grade submissions."},status=403)
        sub=self.get_object()
        raw=request.data.get("marks_obtained")
        if raw is None: return Response({"detail":"marks_obtained is required."},status=400)
        try: marks=Decimal(str(raw))
        except Exception: return Response({"detail":"marks_obtained must be a number."},status=400)
        from django.core.exceptions import ValidationError as DjangoVE
        try: sub.grade(marks,request.data.get("feedback",""),request.user)
        except DjangoVE as e: return Response({"detail":"; ".join(e.messages)},status=400)
        m.AuditEvent.log(t,request.user,"submission.grade",sub)
        return Response(sz.SubmissionSerializer(sub).data,status=200)
class QuizViewSet(TenantViewSet):
    queryset=m.Quiz.objects.select_related("course_space").all(); serializer_class=sz.QuizSerializer; write_roles=LMS_WRITE; search_fields=["title"]; matrix_module="lms"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        return self.queryset.filter(tenant=t,course_space__in=visible_course_spaces(self.request,t))
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("course_space",)); super().perform_create(serializer)
class QuizQuestionViewSet(TenantViewSet):
    queryset=m.QuizQuestion.objects.select_related("quiz","quiz__course_space").all(); write_roles=LMS_WRITE
    def get_serializer_class(self):
        t=self.get_tenant(); role=get_role(self.request,t) if t else None
        return sz.QuizQuestionStudentSerializer if role in ("student","guardian") else sz.QuizQuestionSerializer
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        spaces=visible_course_spaces(self.request,t)
        return self.queryset.filter(tenant=t,quiz__course_space__in=spaces)
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("quiz",)); super().perform_create(serializer)
class QuizAttemptViewSet(TenantViewSet):
    queryset=m.QuizAttempt.objects.select_related("quiz","student").all(); serializer_class=sz.QuizAttemptSerializer; matrix_module="lms"
    write_roles={"owner","admin","principal","teacher","student"}
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(student=stu) if stu else qs.none()
        if role=="guardian": return qs.none()
        return qs
    def create(self,request,*a,**k):
        t=self.get_tenant()
        if t is None: return Response({"detail":"No tenant membership."},status=403)
        role=get_role(request,t)
        quiz=m.Quiz.objects.filter(tenant=t,pk=request.data.get("quiz")).select_related("course_space").first()
        if quiz is None: return Response({"detail":"Quiz not found."},status=404)
        if role=="student":
            stu=own_student(request,t)
            if stu is None: return Response({"detail":"No student record is linked to this account."},status=403)
            req_student=request.data.get("student")
            if req_student is not None and str(req_student)!=str(stu.pk):
                return Response({"detail":"Students can only attempt quizzes for their own record."},status=403)
            student=stu
            if quiz.course_space.section_id!=stu.section_id or not quiz.course_space.is_published:
                return Response({"detail":"Quiz not found."},status=404)
        else:
            student=m.Student.objects.filter(tenant=t,pk=request.data.get("student")).first()
            if student is None: return Response({"detail":"Student not found."},status=404)
            if quiz.course_space.section_id!=student.section_id:
                return Response({"detail":"Student is not in this quiz's section."},status=400)
        answers=request.data.get("answers") or {}
        if not isinstance(answers,dict): return Response({"detail":"answers must be an object mapping question id to chosen option index."},status=400)
        attempt=m.QuizAttempt(tenant=t,quiz=quiz,student=student,answers=answers)
        attempt.compute_score(); attempt.save()
        m.AuditEvent.log(t,request.user,"quiz.attempt",attempt)
        return Response(sz.QuizAttemptSerializer(attempt).data,status=201)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def lms_my_progress(request):
    t=get_tenant(request)
    if t is None: return Response({"detail":"No tenant membership."},status=403)
    stu=own_student(request,t)
    if stu is None: return Response({"detail":"No student record is linked to this account."},status=404)
    spaces=m.CourseSpace.objects.filter(tenant=t,is_published=True,section_id=stu.section_id) if stu.section_id else m.CourseSpace.objects.none()
    lessons_total=m.Lesson.objects.filter(tenant=t,module__course_space__in=spaces).count()
    assignments=m.Assignment.objects.filter(tenant=t,course_space__in=spaces)
    subs=m.Submission.objects.filter(tenant=t,student=stu).select_related("assignment")
    graded=[s for s in subs if s.status=="graded" and s.marks_obtained is not None]
    if graded:
        pcts=[(Decimal(s.marks_obtained)*Decimal("100")/Decimal(s.assignment.max_marks)) for s in graded]
        avg=(sum(pcts,Decimal("0"))/Decimal(len(pcts))).quantize(Decimal("0.01"))
    else: avg=Decimal("0.00")
    attempts=m.QuizAttempt.objects.filter(tenant=t,student=stu).select_related("quiz")
    return Response({"student_id":stu.pk,"student_name":stu.full_name,
        "lessons_total":lessons_total,"assignments_total":assignments.count(),"assignments_submitted":subs.count(),
        "assignments_graded":len(graded),"average_assignment_percent":str(avg),
        "quiz_attempts":[{"quiz_id":a.quiz_id,"quiz_title":a.quiz.title,"score":a.score,"total":a.total,"percentage":str(a.percentage)} for a in attempts]})

# --- Phase 5: Operations ---
# RBAC choices (documented): operations writes = Owner/Admin/Principal.
# Exception: Teachers may issue and return library loans (librarian duty) —
# they cannot manage vehicles, inventory, hostel or certificates.
# Students only ever READ their own transport allocations, loans and certificates.
OPS_WRITE={"owner","admin","principal"}
OPS_LOAN_WRITE={"owner","admin","principal","teacher"}
class VehicleViewSet(TenantViewSet): queryset=m.Vehicle.objects.all(); serializer_class=sz.VehicleSerializer; write_roles=OPS_WRITE; search_fields=["registration","driver_name"]; matrix_module="operations"
class TransportRouteViewSet(TenantViewSet): queryset=m.TransportRoute.objects.prefetch_related("stops"); serializer_class=sz.TransportRouteSerializer; write_roles=OPS_WRITE; search_fields=["name"]
class RouteStopViewSet(TenantViewSet):
    queryset=m.RouteStop.objects.select_related("route").all(); serializer_class=sz.RouteStopSerializer; write_roles=OPS_WRITE
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("route",)); super().perform_create(serializer)
class TransportAllocationViewSet(TenantViewSet):
    queryset=m.TransportAllocation.objects.select_related("student","route","vehicle").all(); serializer_class=sz.TransportAllocationSerializer; write_roles=OPS_WRITE
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(student=stu) if stu else qs.none()
        if role=="guardian": return qs.none()
        return qs
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("student","route","vehicle")); super().perform_create(serializer)
class LibraryItemViewSet(TenantViewSet): queryset=m.LibraryItem.objects.all(); serializer_class=sz.LibraryItemSerializer; write_roles=OPS_WRITE; search_fields=["title","author","category"]; matrix_module="operations"
class LoanViewSet(TenantViewSet):
    queryset=m.Loan.objects.select_related("item","student","staff").all(); serializer_class=sz.LoanSerializer; write_roles=OPS_LOAN_WRITE; matrix_module="operations"; matrix_write_exceptions={"teacher"}
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(student=stu) if stu else qs.none()
        if role=="guardian": return qs.none()
        return qs
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("item","student","staff"))
        t=self.get_tenant(); obj=serializer.save(tenant=t)
        m.AuditEvent.log(t,self.request.user,"library.issue",obj)
    @action(detail=True,methods=["post"],url_path="return")
    def return_loan(self,request,pk=None):
        loan=self.get_object()
        if loan.return_date: return Response({"detail":"This loan has already been returned."},status=400)
        on_date=None
        raw=request.data.get("return_date")
        if raw:
            from datetime import date as _date
            try:
                y,mo,d=[int(x) for x in str(raw).split("-")]; on_date=_date(y,mo,d)
            except Exception: return Response({"detail":"return_date must be YYYY-MM-DD."},status=400)
        from django.core.exceptions import ValidationError as DjangoVE
        try: loan.return_book(on_date)
        except DjangoVE as e: return Response({"detail":"; ".join(e.messages)},status=400)
        m.AuditEvent.log(loan.tenant,request.user,"library.return",loan)
        return Response(sz.LoanSerializer(loan).data,status=200)
class InventoryItemViewSet(TenantViewSet): queryset=m.InventoryItem.objects.all(); serializer_class=sz.InventoryItemSerializer; write_roles=OPS_WRITE; search_fields=["name","category"]; matrix_module="operations"
class StockMovementViewSet(TenantViewSet):
    queryset=m.StockMovement.objects.select_related("item").all(); serializer_class=sz.StockMovementSerializer; write_roles=OPS_WRITE
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("item",))
        t=self.get_tenant(); obj=serializer.save(tenant=t,created_by=self.request.user)
        m.AuditEvent.log(t,self.request.user,"inventory.movement",obj)
class HostelViewSet(TenantViewSet): queryset=m.Hostel.objects.all(); serializer_class=sz.HostelSerializer; write_roles=OPS_WRITE; matrix_module="operations"
class HostelRoomViewSet(TenantViewSet):
    queryset=m.HostelRoom.objects.select_related("hostel").all(); serializer_class=sz.HostelRoomSerializer; write_roles=OPS_WRITE
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("hostel",)); super().perform_create(serializer)
class RoomAllocationViewSet(TenantViewSet):
    queryset=m.RoomAllocation.objects.select_related("room","student").all(); serializer_class=sz.RoomAllocationSerializer; write_roles=OPS_WRITE
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(student=stu) if stu else qs.none()
        if role=="guardian": return qs.none()
        return qs
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("room","student")); super().perform_create(serializer)
class CertificateTemplateViewSet(TenantViewSet): queryset=m.CertificateTemplate.objects.all(); serializer_class=sz.CertificateTemplateSerializer; write_roles=OPS_WRITE; search_fields=["name"]
class IssuedCertificateViewSet(TenantViewSet):
    queryset=m.IssuedCertificate.objects.select_related("template","student").all(); serializer_class=sz.IssuedCertificateSerializer; write_roles=OPS_WRITE; search_fields=["serial_number"]; matrix_module="certificates"
    def get_queryset(self):
        t=self.get_tenant()
        if t is None: return self.queryset.none()
        qs=self.queryset.filter(tenant=t); role=get_role(self.request,t)
        if role=="student":
            stu=own_student(self.request,t)
            return qs.filter(student=stu) if stu else qs.none()
        if role=="guardian": return qs.filter(student__in=guardian_children(self.request,t))
        return qs
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("template","student")); super().perform_create(serializer)
    @action(detail=False,methods=["get"],url_path="verify")
    def verify(self,request):
        """Verify a certificate by code WITHIN the caller's tenant only.
        Returns validity + basic details; no sensitive student data."""
        t=self.get_tenant()
        if t is None: return Response({"detail":"No tenant membership."},status=403)
        code=(request.query_params.get("code") or "").strip()
        if not code: return Response({"detail":"Pass ?code=<verification_code>."},status=400)
        cert=m.IssuedCertificate.objects.filter(tenant=t,verification_code=code).select_related("template","student").first()
        if cert is None: return Response({"valid":False,"detail":"No certificate with this code exists in your institution."},status=404)
        return Response({"valid":cert.is_valid,"status":cert.status,"serial_number":cert.serial_number,
            "student_name":cert.student.full_name,"certificate":cert.template.name,"cert_type":cert.template.cert_type,
            "issue_date":str(cert.issue_date),"institution":t.name})
    @action(detail=True,methods=["post"],url_path="revoke")
    def revoke(self,request,pk=None):
        role=get_role(request,self.get_tenant())
        if role not in ("owner","admin","principal","super_head"):
            return Response({"detail":"Only Owner/Admin/Principal can revoke a certificate."},status=403)
        cert=self.get_object()
        if cert.status=="revoked": return Response({"detail":"Certificate is already revoked."},status=400)
        cert.status="revoked"; cert.save(update_fields=["status"])
        m.AuditEvent.log(cert.tenant,request.user,"certificate.revoke",cert)
        return Response(sz.IssuedCertificateSerializer(cert).data,status=200)

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def operations_stats(request):
    t=get_tenant(request)
    if t is None: return Response({"detail":"No tenant membership."},status=403)
    rooms=m.HostelRoom.objects.filter(tenant=t)
    hostel_capacity=sum(r.capacity for r in rooms)
    hostel_occupied=m.RoomAllocation.objects.filter(tenant=t,check_out__isnull=True).count()
    return Response({"tenant":t.name,
        "vehicles":m.Vehicle.objects.filter(tenant=t).count(),
        "routes":m.TransportRoute.objects.filter(tenant=t).count(),
        "transport_allocations":m.TransportAllocation.objects.filter(tenant=t).count(),
        "library_items":m.LibraryItem.objects.filter(tenant=t).count(),
        "active_loans":m.Loan.objects.filter(tenant=t,return_date__isnull=True).count(),
        "overdue_loans":sum(1 for l in m.Loan.objects.filter(tenant=t,return_date__isnull=True) if l.is_overdue),
        "inventory_items":m.InventoryItem.objects.filter(tenant=t).count(),
        "low_stock_items":sum(1 for i in m.InventoryItem.objects.filter(tenant=t) if i.is_low_stock),
        "hostels":m.Hostel.objects.filter(tenant=t).count(),
        "hostel_rooms":rooms.count(),"hostel_capacity":hostel_capacity,"hostel_occupied":hostel_occupied,
        "certificates_issued":m.IssuedCertificate.objects.filter(tenant=t,status="issued").count(),
        "certificates_revoked":m.IssuedCertificate.objects.filter(tenant=t,status="revoked").count()})

class AuditEventViewSet(TenantViewSet): queryset=m.AuditEvent.objects.all(); serializer_class=sz.AuditEventSerializer; write_roles=set(); matrix_module="audit"
class PlanViewSet(viewsets.ReadOnlyModelViewSet): queryset=m.Plan.objects.all(); serializer_class=sz.PlanSerializer; permission_classes=[IsAuthenticated]
class TenantInfoViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class=sz.TenantSerializer; permission_classes=[IsAuthenticated]
    def get_queryset(self):
        ids=m.Membership.objects.filter(user=self.request.user).values_list("tenant_id",flat=True); return m.Tenant.objects.filter(id__in=ids)

@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([ScopedRateThrottle])
def login_view(request):
    request.throttle_scope="login"
    username=request.data.get("username") or ""
    delay=_login_delay_seconds(_recent_login_fails(username))
    if delay: _time.sleep(delay)
    user=authenticate(username=username,password=request.data.get("password"))
    if not user:
        from django.contrib.auth.models import User as _User
        _record_login_attempt(request,username,_User.objects.filter(username=username).first(),False)
        return Response({"detail":"Invalid credentials."},status=401)
    _record_login_attempt(request,username,user,True)
    login(request,user); return Response({"detail":"Logged in.","username":user.username})
login_view.cls.throttle_scope="login"

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def stats_view(request):
    t=get_tenant(request)
    if t is None: return Response({"detail":"No tenant membership."},status=403)
    today=timezone.localdate()
    total_students=m.Student.objects.filter(tenant=t,status="active").count()
    total_staff=m.Staff.objects.filter(tenant=t).count()
    records=m.AttendanceRecord.objects.filter(tenant=t,session__date=today)
    att_pct=0
    if records.exists(): att_pct=round(records.filter(status__in=["present","late"]).count()*100/records.count(),1)
    invoices=m.Invoice.objects.filter(tenant=t).prefetch_related("lines","payments")
    total_due=sum((i.total for i in invoices),Decimal("0")); collected=sum((i.paid for i in invoices),Decimal("0"))
    return Response({"tenant":t.name,"students":total_students,"staff":total_staff,"attendance_today_percent":att_pct,"fees_collected":str(collected),"fees_dues":str(total_due-collected),"fees_total":str(total_due),"admissions_pending":m.AdmissionApplication.objects.filter(tenant=t,status="pending").count(),"currency":t.currency})

# --- Web session login / logout / dashboard (login-first flow) ---
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache

def csrf_failure(request, reason=""):
    """Friendly CSRF page (stale login form etc.) instead of raw Django 403."""
    from django.http import JsonResponse
    if request.path.startswith("/api/"):
        return JsonResponse({"detail":"Security check failed. Please refresh the page and try again."},status=403)
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    login_url = "/login/" + (f"?next={nxt}" if nxt.startswith("/") else "")
    return render(request,"core/csrf_failure.html",{"login_url":login_url},status=403)

def page_not_found(request, exception=None):
    """Styled 404 with a way back (handler404). API paths keep JSON."""
    from django.http import JsonResponse
    if request.path.startswith("/api/"):
        return JsonResponse({"detail":"Not found."},status=404)
    home = "/"
    if getattr(request,"user",None) is not None and request.user.is_authenticated:
        from .visibility import portal_home_url
        role = get_role(request, get_tenant(request))
        if role: home = portal_home_url(role)
    return render(request,"core/404.html",{"home_url":home},status=404)

# --- Login protection: account-based counting, progressive delay, math CAPTCHA ---
# No hard lock (an attacker must not be able to lock a real user out).
# Failures are counted per ACCOUNT in the database (LoginAttempt), so IP
# rotation does not reset the count. After 3 failures: math CAPTCHA +
# growing delay (1s, 2s, 4s ... capped). Token-bucket style cap: 10 account
# failures / 15 min keeps CAPTCHA + max delay until the window passes.
# NOTE: on ephemeral SQLite this is per-instance; permanent PostgreSQL
# makes the count shared across instances automatically.
import random as _random
import time as _time
from datetime import timedelta as _timedelta

LOGIN_CAPTCHA_AFTER = 3
LOGIN_BUCKET_FAILS = 10
LOGIN_WINDOW_MINUTES = 15
LOGIN_MAX_DELAY_SECONDS = 16

def _client_ip(request):
    return request.META.get("REMOTE_ADDR") or None

def _recent_login_fails(username):
    """Failed attempts for this account since last success, within window."""
    since = timezone.now() - _timedelta(minutes=LOGIN_WINDOW_MINUTES)
    qs = m.LoginAttempt.objects.filter(username=(username or "").strip().lower(),
                                       created_at__gte=since)
    last_success = qs.filter(success=True).order_by("-created_at").first()
    if last_success is not None:
        qs = qs.filter(created_at__gt=last_success.created_at)
    return qs.filter(success=False).count()

def _login_delay_seconds(fails):
    if fails < LOGIN_CAPTCHA_AFTER:
        return 0
    return min(2 ** (fails - LOGIN_CAPTCHA_AFTER), LOGIN_MAX_DELAY_SECONDS)

def _record_login_attempt(request, username, user, success):
    attempt = m.LoginAttempt.objects.create(
        user=user, username=(username or "").strip().lower(),
        ip_address=_client_ip(request), success=success)
    tenant = None
    if user is not None:
        mem = m.Membership.objects.filter(user=user).select_related("tenant").first()
        tenant = mem.tenant if mem else None
    m.AuditEvent.log(tenant, user,
                     "auth.login_success" if success else "auth.login_failed", attempt)
    return attempt

def _captcha_challenge(request, regenerate=False):
    if regenerate or "captcha_a" not in request.session:
        request.session["captcha_a"] = _random.randint(2, 9)
        request.session["captcha_b"] = _random.randint(2, 9)
    return request.session["captcha_a"], request.session["captcha_b"]

@never_cache
def web_login(request):
    """Real ERP login page (Django session auth). Generic errors only — no user enumeration."""
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    if request.user.is_authenticated:
        return redirect(nxt if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}) else "/")
    error = ""
    captcha_required = bool(request.session.get("login_captcha_required"))
    if request.method == "POST":
        username = request.POST.get("username", "")
        password = request.POST.get("password", "")
        fails = _recent_login_fails(username)
        captcha_required = captcha_required or fails >= LOGIN_CAPTCHA_AFTER
        delay = _login_delay_seconds(fails)
        if delay:
            _time.sleep(delay)
        captcha_ok = True
        if captcha_required:
            expected = request.session.get("captcha_a", 0) + request.session.get("captcha_b", 0) \
                if "captcha_a" in request.session else None
            try:
                given = int(request.POST.get("captcha_answer") or "")
            except (TypeError, ValueError):
                given = None
            captcha_ok = expected is not None and given == expected
        if not captcha_ok:
            from django.contrib.auth.models import User as _User
            _record_login_attempt(request, username,
                                  _User.objects.filter(username=username).first(), False)
            request.session["login_captcha_required"] = True
            _captcha_challenge(request, regenerate=True)
            captcha_required = True
            error = "Please solve the small maths question below, then try again."
        else:
            user = authenticate(request, username=username, password=password)
            if user is not None and user.is_active:
                _record_login_attempt(request, username, user, True)
                request.session.pop("login_captcha_required", None)
                request.session.pop("captcha_a", None)
                request.session.pop("captcha_b", None)
                login(request, user)
                return redirect(nxt if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}) else "/")
            from django.contrib.auth.models import User as _User
            _record_login_attempt(request, username,
                                  _User.objects.filter(username=username).first(), False)
            if _recent_login_fails(username) >= LOGIN_CAPTCHA_AFTER:
                request.session["login_captcha_required"] = True
                _captcha_challenge(request, regenerate=True)
                captcha_required = True
            error = "Invalid username or password."
    captcha_a = captcha_b = None
    if captcha_required:
        captcha_a, captcha_b = _captcha_challenge(request)
    return render(request, "core/login.html",
                  {"error": error, "next": nxt, "captcha_required": captcha_required,
                   "captcha_a": captcha_a, "captcha_b": captcha_b})


def web_logout(request):
    auth_logout(request)
    return redirect("/login/")

@login_required
def dashboard(request):
    """Root: send every role to its own portal home."""
    from .visibility import portal_home_url
    tenant=get_tenant(request)
    role=get_role(request,tenant)
    if role is None:
        return render(request,"core/portal/no_access.html",status=403)
    return redirect(portal_home_url(role))

# --- Phase 6: Governed Local AI Platform ---
# Deterministic local rules/statistics only. This code never calls an LLM or
# any external AI service. Intent matching is intentionally small, documented,
# and auditable; unsupported questions receive an honest unsupported response.
AI_SUPPORTED_QUESTIONS=[
    "What is the attendance summary?",
    "What is the fee collection summary?",
    "Who are the top students?",
    "Show the latest results summary.",
    "Which students are at risk?",
    "What is the staff and payroll summary?",
    "Which library books are overdue?",
]
AI_INTENT_SOURCES={
    "attendance_summary":["AttendanceSession","AttendanceRecord"],
    "fee_summary":["Invoice","InvoiceLine","Payment"],
    "top_students":["StudentResult","Exam"],
    "results_summary":["StudentResult","Exam"],
    "at_risk":["AttendanceRecord","Invoice","Payment"],
    "payroll_summary":["Staff","PayrollPeriod","Payslip"],
    "library_overdue":["Loan","LibraryItem"],
}
AI_MANAGEMENT_ROLES={"owner","admin","principal","director","super_head"}
def _ai_own_student(request,tenant):
    return own_student(request,tenant)
def _ai_classify_question(question):
    q=(question or "").lower()
    if any(x in q for x in ("at risk","at-risk","risk students","students at risk","in danger")): return "at_risk"
    if any(x in q for x in ("top student","top students","best student","best students","highest marks","topper")): return "top_students"
    if any(x in q for x in ("payroll","salary","salaries","staff summary","staff and payroll")): return "payroll_summary"
    if any(x in q for x in ("library","overdue book","books overdue","book is overdue")): return "library_overdue"
    if any(x in q for x in ("result","results","marks","exam performance","grades")): return "results_summary"
    if any(x in q for x in ("fee","fees","dues","collection","unpaid","overdue payment")): return "fee_summary"
    if any(x in q for x in ("attendance","absent","present today","attendance summary")): return "attendance_summary"
    return "unsupported"
def _ai_permission(intent,role):
    """Return (allowed, reason). Personal data is denied rather than broadened."""
    if role in AI_MANAGEMENT_ROLES: return True,""
    if role=="teacher":
        if intent=="payroll_summary": return False,"Payroll summaries are limited to Owner, Admin, Principal and Accountant."
        return True,""
    if role=="accountant":
        if intent in ("attendance_summary","fee_summary","payroll_summary","library_overdue"): return True,""
        return False,"Accountant access does not include student marks, rankings or combined at-risk profiles."
    if role=="student":
        if intent in ("attendance_summary","fee_summary","results_summary","library_overdue"): return True,""
        return False,"Students can only ask about their own attendance, fees, published results and library loans."
    if role=="guardian":
        return False,"Guardian AI access is disabled until a verified guardian-to-student account link is available."
    return False,"Your role cannot use this AI intent."
def _ai_student_scope(request,tenant,role):
    if role=="student": return _ai_own_student(request,tenant)
    return None
def _ai_mentions_other_student(request,tenant,role,question):
    if role!="student": return None
    own=_ai_own_student(request,tenant)
    q=(question or "").lower()
    for stu in m.Student.objects.filter(tenant=tenant):
        if own and stu.pk==own.pk: continue
        if stu.full_name.lower() in q or stu.admission_no.lower() in q: return stu
    return None
def _attendance_data(tenant,student=None):
    qs=m.AttendanceRecord.objects.filter(tenant=tenant)
    if student is not None: qs=qs.filter(student=student)
    total=qs.count(); attended=qs.filter(status__in=["present","late"]).count()
    present=qs.filter(status="present").count()
    absent=qs.filter(status="absent").count(); late=qs.filter(status="late").count(); leave=qs.filter(status="leave").count()
    pct=(Decimal(attended)*Decimal("100")/Decimal(total)).quantize(Decimal("0.01")) if total else Decimal("0.00")
    return {"records":total,"attended":attended,"present":present,"absent":absent,"late":late,"leave":leave,"attendance_percent":str(pct)}
def _invoice_totals(invoices):
    total=Decimal("0.00"); collected=Decimal("0.00"); due=Decimal("0.00"); overdue_due=Decimal("0.00"); overdue_count=0
    today=timezone.localdate()
    for inv in invoices:
        total+=inv.total; collected+=inv.paid; bal=inv.balance; due+=bal
        if bal>0 and inv.due_date<today: overdue_due+=bal; overdue_count+=1
    return {"invoice_count":len(invoices),"total":str(total.quantize(Decimal("0.01"))),"collected":str(collected.quantize(Decimal("0.01"))),"balance_due":str(due.quantize(Decimal("0.01"))),"overdue_balance":str(overdue_due.quantize(Decimal("0.01"))),"overdue_invoices":overdue_count}
def _fee_data(tenant,student=None):
    qs=m.Invoice.objects.filter(tenant=tenant,is_deleted=False).prefetch_related("lines","payments").order_by("id")
    if student is not None: qs=qs.filter(student=student)
    return _invoice_totals(list(qs))
def _latest_result_rows(tenant,student=None,limit=5):
    exam=m.Exam.objects.filter(tenant=tenant,results__isnull=False).order_by("-id").first()
    if exam is None: return None,[]
    qs=m.StudentResult.objects.filter(tenant=tenant,exam=exam).select_related("student","exam").order_by("-percentage","student__full_name")
    if student is not None: qs=qs.filter(student=student)
    return exam,list(qs[:limit])
def _at_risk_rows(tenant,student=None,threshold=75):
    students=m.Student.objects.filter(tenant=tenant,status="active",is_deleted=False).order_by("full_name")
    if student is not None: students=students.filter(pk=student.pk)
    rows=[]; today=timezone.localdate()
    for stu in students:
        reasons=[]; att=_attendance_data(tenant,stu)
        pct=Decimal(att["attendance_percent"])
        if att["records"] and pct<Decimal(threshold): reasons.append(f"Attendance is {pct}% (below {threshold}%)")
        overdue=Decimal("0.00"); overdue_invoices=0
        for inv in m.Invoice.objects.filter(tenant=tenant,student=stu,is_deleted=False).prefetch_related("lines","payments"):
            if inv.balance>0 and inv.due_date<today: overdue+=inv.balance; overdue_invoices+=1
        if overdue>0: reasons.append(f"Overdue fees of PKR {overdue} across {overdue_invoices} invoice(s)")
        latest=m.StudentResult.objects.filter(tenant=tenant,student=stu,status="published").select_related("exam").order_by("-exam_id","-id").first()
        if latest is not None and latest.percentage<Decimal("50"):
            reasons.append(f"Latest result {latest.percentage}% in {latest.exam.name} needs support")
        if reasons:
            rows.append({"student_id":stu.pk,"student_name":stu.full_name,"admission_no":stu.admission_no,"attendance_percent":att["attendance_percent"],"attendance_records":att["records"],"overdue_balance":str(overdue.quantize(Decimal("0.01"))),"reasons":reasons})
    return rows
def _ai_answer(intent,request,tenant,role,question=""):
    own=_ai_student_scope(request,tenant,role)
    if intent=="attendance_summary":
        d=_attendance_data(tenant,own)
        scope="your" if own else "the institution's"
        text=(f"{scope.capitalize()} attendance is {d['attendance_percent']}% from {d['records']} record(s): "
              f"{d['present']} present, {d['late']} late, {d['absent']} absent and {d['leave']} on leave.")
        if "improve" in (question or "").lower() or Decimal(d["attendance_percent"])<Decimal("90"):
            text+=(" To improve it: follow up every absence with the guardian the same day, "
                   "send a reminder before the school day starts, recognise classes with full attendance each week, "
                   "and review students below 75% individually to find the real reason (transport, health or timetable).")
        return text,d
    if intent=="fee_summary":
        d=_fee_data(tenant,own)
        scope="Your" if own else "The institution's"
        return f"{scope} fee position is PKR {d['collected']} collected, PKR {d['balance_due']} still due, and PKR {d['overdue_balance']} overdue across {d['overdue_invoices']} invoice(s).",d
    if intent in ("top_students","results_summary"):
        exam,rows=_latest_result_rows(tenant,own,limit=5 if intent=="top_students" else 10)
        if exam is None: return "No computed student results are available yet.",{"exam":None,"results":[]}
        result_data=[{"student_id":r.student_id,"student_name":r.student.full_name,"percentage":str(r.percentage),"grade":r.overall_grade,"gpa":str(r.gpa),"rank":r.rank,"status":r.status} for r in rows]
        if own:
            if not rows: return "No computed result for your record is available yet.",{"exam_id":exam.pk,"exam_name":exam.name,"results":[]}
            r=rows[0]; return f"Your result in {exam.name} is {r.percentage}% ({r.overall_grade}), GPA {r.gpa}.",{"exam_id":exam.pk,"exam_name":exam.name,"results":result_data}
        if intent=="top_students":
            names=", ".join(f"{r['student_name']} ({r['percentage']}%)" for r in result_data)
            return f"Top students in {exam.name}: {names}.",{"exam_id":exam.pk,"exam_name":exam.name,"results":result_data}
        if rows:
            avg=(sum((r.percentage for r in rows),Decimal("0"))/Decimal(len(rows))).quantize(Decimal("0.01")); passed=sum(1 for r in rows if r.passed)
            return f"For {exam.name}, {len(rows)} result(s) are available; the shown average is {avg}% and {passed} of those students passed.",{"exam_id":exam.pk,"exam_name":exam.name,"average_percent":str(avg),"passed":passed,"results":result_data}
        return f"No results are available for {exam.name}.",{"exam_id":exam.pk,"exam_name":exam.name,"results":[]}
    if intent=="at_risk":
        rows=_at_risk_rows(tenant)
        if not rows:
            return "No active student is currently at risk: attendance, overdue fees and latest results all look fine.",{"threshold_percent":75,"count":0,"students":[]}
        lines=[f"{r['student_name']} ({r['admission_no']}): " + "; ".join(r["reasons"]) for r in rows]
        return (f"{len(rows)} active student(s) need attention. " + " | ".join(lines)),{"threshold_percent":75,"count":len(rows),"students":rows}
    if intent=="payroll_summary":
        period=m.PayrollPeriod.objects.filter(tenant=tenant).order_by("-year","-month").first()
        slips=list(m.Payslip.objects.filter(tenant=tenant,period=period).select_related("staff")) if period else []
        gross=sum((s.gross_pay for s in slips),Decimal("0.00")); net=sum((s.net_pay for s in slips),Decimal("0.00"))
        d={"staff_count":m.Staff.objects.filter(tenant=tenant).count(),"period":(f"{period.year}-{period.month:02d}" if period else None),"payslips":len(slips),"gross_pay":str(gross.quantize(Decimal("0.01"))),"net_pay":str(net.quantize(Decimal("0.01")))}
        return f"There are {d['staff_count']} staff member(s). The latest payroll period {d['period'] or 'is not available'} has {len(slips)} payslip(s), gross PKR {d['gross_pay']} and net PKR {d['net_pay']}.",d
    if intent=="library_overdue":
        qs=m.Loan.objects.filter(tenant=tenant,return_date__isnull=True,due_date__lt=timezone.localdate()).select_related("item","student","staff").order_by("due_date")
        if own: qs=qs.filter(student=own)
        rows=[{"loan_id":l.pk,"item":l.item.title,"borrower":l.borrower_name,"due_date":str(l.due_date),"days_overdue":(timezone.localdate()-l.due_date).days} for l in qs]
        return f"{len(rows)} library loan(s) are overdue.",{"count":len(rows),"loans":rows}
    return "This question is not supported.",{}
def _ai_log(tenant,user,role,question,intent,status_value,sources,summary):
    log=m.AIQueryLog.objects.create(tenant=tenant,user=user if getattr(user,"is_authenticated",False) else None,role=role or "",question=question,intent=intent,status=status_value,sources=sources,response_summary=summary[:1000])
    m.AuditEvent.log(tenant,user,"ai.ask",log)
    return log

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def ai_ask(request):
    t=get_tenant(request)
    if t is None: return Response({"detail":"No tenant membership."},status=403)
    role=get_role(request,t)
    question=str(request.data.get("question") or "").strip()
    if not question: return Response({"detail":"question is required."},status=400)
    intent=_ai_classify_question(question)
    sources=AI_INTENT_SOURCES.get(intent,[])
    if intent=="unsupported":
        answer="I cannot answer that with the governed local EduCore engine. I only answer the supported questions listed here, using tenant data you are allowed to see."
        log=_ai_log(t,request.user,role,question,intent,"unsupported",sources,answer)
        return Response({"answer":answer,"intent":intent,"status":"unsupported","sources":sources,"supported_questions":AI_SUPPORTED_QUESTIONS,"query_log_id":log.pk})
    other=_ai_mentions_other_student(request,t,role,question)
    if other is not None:
        answer="Students cannot use AI to access another student's record."
        log=_ai_log(t,request.user,role,question,intent,"denied",sources,answer)
        return Response({"answer":answer,"intent":intent,"status":"denied","sources":sources,"supported_questions":AI_SUPPORTED_QUESTIONS,"query_log_id":log.pk},status=403)
    allowed,reason=_ai_permission(intent,role)
    if not allowed:
        log=_ai_log(t,request.user,role,question,intent,"denied",sources,reason)
        return Response({"answer":reason,"intent":intent,"status":"denied","sources":sources,"supported_questions":AI_SUPPORTED_QUESTIONS,"query_log_id":log.pk},status=403)
    answer,data=_ai_answer(intent,request,t,role,question)
    log=_ai_log(t,request.user,role,question,intent,"answered",sources,answer)
    return Response({"answer":answer,"intent":intent,"status":"answered","sources":sources,"data":data,"supported_questions":AI_SUPPORTED_QUESTIONS,"query_log_id":log.pk})

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def ai_insights(request):
    t=get_tenant(request)
    if t is None: return Response({"detail":"No tenant membership."},status=403)
    role=get_role(request,t)
    if role=="guardian": return Response({"detail":"Guardian AI access is disabled until a verified guardian-to-student account link is available."},status=403)
    own=_ai_student_scope(request,t,role)
    insights=[]
    if role in AI_MANAGEMENT_ROLES or role=="teacher":
        risk=_at_risk_rows(t); low_att=[r for r in risk if Decimal(r["attendance_percent"])<Decimal("75") and r["attendance_records"]]
        if low_att: insights.append({"code":"low_attendance","title":"Low attendance","message":f"{len(low_att)} student(s) have attendance below 75%.","severity":"high","source":"AttendanceRecord","count":len(low_att)})
        fees=_fee_data(t)
        if Decimal(fees["overdue_balance"])>0: insights.append({"code":"fees_overdue","title":"Fees overdue","message":f"PKR {fees['overdue_balance']} is overdue across {fees['overdue_invoices']} invoice(s).","severity":"high" if Decimal(fees["overdue_balance"])>=Decimal("10000") else "medium","source":"Invoice/Payment","amount":fees["overdue_balance"],"count":fees["overdue_invoices"]})
    elif own:
        att=_attendance_data(t,own); fees=_fee_data(t,own)
        if att["records"] and Decimal(att["attendance_percent"])<Decimal("75"): insights.append({"code":"own_low_attendance","title":"Your attendance needs attention","message":f"Your attendance is {att['attendance_percent']}% (below 75%).","severity":"high","source":"AttendanceRecord"})
        if Decimal(fees["overdue_balance"])>0: insights.append({"code":"own_fees_overdue","title":"Your fees are overdue","message":f"PKR {fees['overdue_balance']} is overdue.","severity":"medium","source":"Invoice/Payment","amount":fees["overdue_balance"]})
    overdue_loans=m.Loan.objects.filter(tenant=t,return_date__isnull=True,due_date__lt=timezone.localdate())
    if own: overdue_loans=overdue_loans.filter(student=own)
    loan_count=overdue_loans.count()
    if loan_count: insights.append({"code":"library_overdue","title":"Library books overdue","message":f"{loan_count} library loan(s) are overdue.","severity":"medium","source":"Loan","count":loan_count})
    if role in AI_MANAGEMENT_ROLES:
        low_stock=sum(1 for i in m.InventoryItem.objects.filter(tenant=t) if i.is_low_stock)
        if low_stock: insights.append({"code":"low_stock","title":"Low stock","message":f"{low_stock} inventory item(s) are at or below the low-stock threshold.","severity":"medium","source":"InventoryItem","count":low_stock})
    return Response({"tenant":t.name,"role":role,"insights":insights,"supported_questions":AI_SUPPORTED_QUESTIONS})

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def ai_at_risk(request):
    t=get_tenant(request)
    if t is None: return Response({"detail":"No tenant membership."},status=403)
    role=get_role(request,t)
    if role=="student":
        own=_ai_student_scope(request,t,role); rows=_at_risk_rows(t,own)
    elif role in AI_MANAGEMENT_ROLES or role=="teacher":
        rows=_at_risk_rows(t)
    else:
        return Response({"detail":"Your role cannot access combined at-risk student profiles."},status=403)
    return Response({"tenant":t.name,"threshold_percent":75,"count":len(rows),"students":rows,"sources":AI_INTENT_SOURCES["at_risk"]})

# --- Phase 7: Integrations & Mobile Readiness ---
# Stub boundary: messages can be configured, rendered and queued locally.
# Dispatch only changes the local record to "stubbed_not_sent". No provider
# endpoint is contacted and no real message is ever claimed as sent.
INTEGRATION_WRITE={"owner","admin","principal","accountant","teacher"}
class IntegrationConfigViewSet(TenantViewSet):
    queryset=m.IntegrationConfig.objects.all(); serializer_class=sz.IntegrationConfigSerializer; write_roles={"owner","admin"}
class OutboundMessageViewSet(TenantViewSet):
    queryset=m.OutboundMessage.objects.select_related("student").all(); serializer_class=sz.OutboundMessageSerializer; write_roles=INTEGRATION_WRITE
    def create(self,request,*a,**k):
        return Response({"detail":"Use POST /api/v1/integrations/send/ to queue a templated message."},status=405)
    @action(detail=True,methods=["post"],url_path="dispatch")
    def dispatch_stub(self,request,pk=None):
        msg=self.get_object()
        if msg.status!="queued": return Response({"detail":"This message has already passed through the stub; it was not sent."},status=400)
        msg.mark_stubbed(); m.AuditEvent.log(msg.tenant,request.user,"integration.dispatch_stub",msg)
        data=sz.OutboundMessageSerializer(msg).data; data["delivery_state"]="not_sent"; data["note"]=msg.stub_note
        return Response(data,status=200)
class EventViewSet(TenantViewSet):
    queryset=m.Event.objects.all(); serializer_class=sz.EventSerializer; write_roles={"owner","admin","principal","teacher"}; search_fields=["title","attendees"]
class QRAttendanceSessionViewSet(TenantViewSet):
    queryset=m.QRAttendanceSession.objects.select_related("section","section__grade").all(); serializer_class=sz.QRAttendanceSessionSerializer; write_roles={"owner","admin","principal","teacher"}
    def perform_create(self,serializer):
        _check_related_tenant(self,serializer,("section",))
        t=self.get_tenant(); obj=serializer.save(tenant=t,created_by=self.request.user); m.AuditEvent.log(t,self.request.user,"qr.session.create",obj)

def _integration_recipient(tenant,student,channel,supplied):
    if supplied: return str(supplied).strip()
    link=m.GuardianStudentLink.objects.filter(tenant=tenant,student=student).select_related("guardian").order_by("id").first()
    if link:
        return link.guardian.email if channel=="email" else link.guardian.phone
    return ""
def _render_integration_message(tenant,template,student):
    if template=="fee_reminder":
        d=_fee_data(tenant,student)
        return (f"Fee reminder for {student.full_name}",
                f"Dear guardian, this is a fee reminder for {student.full_name} at {tenant.name}. Total fees: PKR {d['total']}. Collected: PKR {d['collected']}. Balance due: PKR {d['balance_due']}. Overdue balance: PKR {d['overdue_balance']}. Please contact the school office for payment options.")
    if template=="attendance_alert":
        d=_attendance_data(tenant,student)
        latest=m.AttendanceRecord.objects.filter(tenant=tenant,student=student).select_related("session").order_by("-session__date","-id").first()
        latest_text=f"Latest recorded status: {latest.status} on {latest.session.date}." if latest else "No attendance record is available yet."
        return (f"Attendance update for {student.full_name}",
                f"Attendance update for {student.full_name} at {tenant.name}: {d['attendance_percent']}% from {d['records']} record(s). {latest_text}")
    if template=="result_published":
        result=m.StudentResult.objects.filter(tenant=tenant,student=student,status="published").select_related("exam").order_by("-exam_id","-id").first()
        if result is None: return None
        return (f"Result published for {student.full_name}",
                f"The result for {student.full_name} in {result.exam.name} has been published: {result.percentage}% ({result.overall_grade}), GPA {result.gpa}. Please sign in to EduCore to view the report card.")
    return None

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def integration_send(request):
    t=get_tenant(request)
    if t is None: return Response({"detail":"No tenant membership."},status=403)
    role=get_role(request,t)
    if role not in INTEGRATION_WRITE: return Response({"detail":"Your role cannot queue integration messages."},status=403)
    channel=str(request.data.get("channel") or "").lower(); template=str(request.data.get("template") or "")
    if channel not in dict(m.INTEGRATION_CHANNELS): return Response({"detail":"channel must be email, sms or whatsapp."},status=400)
    if template not in dict(m.MESSAGE_TEMPLATES): return Response({"detail":"template must be fee_reminder, attendance_alert or result_published."},status=400)
    student=m.Student.objects.filter(tenant=t,pk=request.data.get("student")).first()
    if student is None: return Response({"detail":"A valid student in your institution is required."},status=400)
    recipient=_integration_recipient(t,student,channel,request.data.get("recipient"))
    if not recipient: return Response({"detail":"recipient is required when no guardian contact is linked to this student."},status=400)
    rendered=_render_integration_message(t,template,student)
    if rendered is None: return Response({"detail":"No published result is available for this student."},status=400)
    subject,body=rendered
    config=m.IntegrationConfig.objects.filter(tenant=t,channel=channel).first()
    msg=m.OutboundMessage.objects.create(tenant=t,channel=channel,recipient=recipient,template=template,subject=subject,body=body,student=student,status="queued",stub_note="Queued locally only — not dispatched and not sent.")
    m.AuditEvent.log(t,request.user,"integration.queue",msg)
    data=sz.OutboundMessageSerializer(msg).data; data["delivery_state"]="queued_not_sent"; data["provider_configured"]=bool(config); data["provider_enabled"]=bool(config and config.is_enabled); data["note"]="Queued locally only. No provider was contacted and nothing was sent."
    return Response(data,status=201)

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def qr_attendance_check_in(request):
    t=get_tenant(request)
    if t is None: return Response({"detail":"No tenant membership."},status=403)
    role=get_role(request,t)
    if role not in INTEGRATION_WRITE and role!="student": return Response({"detail":"Your role cannot use QR attendance."},status=403)
    token=str(request.data.get("token") or "").strip(); student_id=request.data.get("student")
    if not token or not student_id: return Response({"detail":"token and student are required."},status=400)
    qr=m.QRAttendanceSession.objects.filter(tenant=t,token=token).select_related("section","section__grade").first()
    if qr is None: return Response({"detail":"Invalid QR attendance token for your institution."},status=404)
    if role=="student":
        own=own_student(request,t)
        if own is None or str(own.pk)!=str(student_id): return Response({"detail":"Students can only check in for their own record."},status=403)
        student=own
    else:
        student=m.Student.objects.filter(tenant=t,pk=student_id).first()
        if student is None: return Response({"detail":"Student not found in your institution."},status=404)
    if student.section_id!=qr.section_id: return Response({"detail":"Student is not a member of this QR session's section."},status=400)
    session,_=m.AttendanceSession.objects.get_or_create(tenant=t,grade=qr.section.grade,section=qr.section,date=qr.date,defaults={"taken_by":request.user})
    if m.AttendanceRecord.objects.filter(tenant=t,session=session,student=student).exists():
        return Response({"detail":"Duplicate check-in: attendance is already marked for this student and date."},status=400)
    record=m.AttendanceRecord.objects.create(tenant=t,session=session,student=student,status="present")
    m.AuditEvent.log(t,request.user,"qr.checkin",record)
    return Response({"detail":"Attendance marked present.","attendance_record_id":record.pk,"session_id":session.pk,"qr_session_id":qr.pk,"student_id":student.pk,"student_name":student.full_name,"date":str(qr.date),"status":record.status},status=201)

def manifest_view(request):
    from django.http import JsonResponse
    return JsonResponse({"name":"EduCore AI","short_name":"EduCore","description":"School and college ERP, LMS and governed local AI.","start_url":"/","scope":"/","display":"standalone","orientation":"portrait-primary","background_color":"#0f172a","theme_color":"#0ea5e9","icons":[{"src":"/static/core/icons/icon-192.png","sizes":"192x192","type":"image/png","purpose":"any"},{"src":"/static/core/icons/icon-512.png","sizes":"512x512","type":"image/png","purpose":"any"}]})
def service_worker_view(request):
    from django.http import HttpResponse
    from pathlib import Path
    path=Path(__file__).resolve().parent/"static"/"core"/"service-worker.js"
    response=HttpResponse(path.read_text(),content_type="application/javascript"); response["Service-Worker-Allowed"]="/"; response["Cache-Control"]="no-cache"
    return response
