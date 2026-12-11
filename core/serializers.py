from rest_framework import serializers
from . import models as m
def s(model,extra=None,ro=None):
    fields="__all__" if extra is None else extra
    return type(model.__name__+"Serializer",(serializers.ModelSerializer,),{"Meta":type("Meta",(),{"model":model,"fields":fields,"read_only_fields":ro or ["tenant"]})})
TenantSerializer=s(m.Tenant); PlanSerializer=s(m.Plan); CampusSerializer=s(m.Campus); AcademicYearSerializer=s(m.AcademicYear)
GradeLevelSerializer=s(m.GradeLevel); SectionSerializer=s(m.Section); SubjectSerializer=s(m.Subject); StaffSerializer=s(m.Staff)
GuardianSerializer=s(m.Guardian); StudentSerializer=s(m.Student); GuardianStudentLinkSerializer=s(m.GuardianStudentLink)
AdmissionApplicationSerializer=s(m.AdmissionApplication); AttendanceSessionSerializer=s(m.AttendanceSession); AttendanceRecordSerializer=s(m.AttendanceRecord)
FeeStructureSerializer=s(m.FeeStructure); FeeItemSerializer=s(m.FeeItem); AnnouncementSerializer=s(m.Announcement); AuditEventSerializer=s(m.AuditEvent)
class InvoiceLineSerializer(serializers.ModelSerializer):
    class Meta: model=m.InvoiceLine; fields="__all__"; read_only_fields=["tenant"]
class InvoiceSerializer(serializers.ModelSerializer):
    lines=InvoiceLineSerializer(many=True,read_only=True); total=serializers.DecimalField(max_digits=12,decimal_places=2,read_only=True); paid=serializers.DecimalField(max_digits=12,decimal_places=2,read_only=True); balance=serializers.DecimalField(max_digits=12,decimal_places=2,read_only=True); status=serializers.CharField(read_only=True)
    class Meta: model=m.Invoice; fields="__all__"; read_only_fields=["tenant"]
class PaymentSerializer(serializers.ModelSerializer):
    class Meta: model=m.Payment; fields="__all__"; read_only_fields=["tenant"]
    def validate(self,data):
        # Never accept raw card fields
        for k in list(self.initial_data.keys()):
            if k.lower() in ("card_number","cvv","card","pan"): raise serializers.ValidationError("Raw card data is not accepted.")
        return data
RoomSerializer=s(m.Room); TeacherAvailabilitySerializer=s(m.TeacherAvailability)
SalaryComponentSerializer=s(m.SalaryComponent); StaffSalarySerializer=s(m.StaffSalary)
PayrollPeriodSerializer=s(m.PayrollPeriod)
class PayslipSerializer(serializers.ModelSerializer):
    staff_name=serializers.CharField(source="staff.full_name",read_only=True)
    class Meta: model=m.Payslip; fields="__all__"; read_only_fields=["tenant"]
class TimetableSlotSerializer(serializers.ModelSerializer):
    subject_name=serializers.CharField(source="subject.name",read_only=True)
    teacher_name=serializers.CharField(source="teacher.full_name",read_only=True)
    room_code=serializers.CharField(source="room.code",read_only=True)
    section_name=serializers.SerializerMethodField()
    def get_section_name(self,obj): return f"{obj.section.grade.name} {obj.section.name}"
    class Meta: model=m.TimetableSlot; fields="__all__"; read_only_fields=["tenant"]
    def validate(self,data):
        merged={f.name:getattr(self.instance,f.name,None) for f in m.TimetableSlot._meta.fields if f.name not in ("id","tenant","created_at")}
        merged.update({k:v for k,v in data.items()})
        obj=m.TimetableSlot(**{k:v for k,v in merged.items() if k in [f.name for f in m.TimetableSlot._meta.fields]})
        if self.instance: obj.pk=self.instance.pk
        # tenant is set at save-time by the viewset; attach it for the conflict check
        view=getattr(self.context.get("view"),"get_tenant",None) if self.context.get("view") else None
        tenant=view() if view else None
        if tenant is not None: obj.tenant=tenant
        from django.core.exceptions import ValidationError as DjangoVE
        try: obj.clean()
        except DjangoVE as e: raise serializers.ValidationError(getattr(e,"message_dict",None) or {"detail":e.messages})
        return data
class ReceiptSerializer(serializers.ModelSerializer):
    class Meta: model=m.Receipt; fields="__all__"; read_only_fields=["tenant"]
# --- Phase 3: Exams & Results ---
GradeScaleSerializer=s(m.GradeScale); GradeBandSerializer=s(m.GradeBand); ExamSerializer=s(m.Exam); ExamSubjectSerializer=s(m.ExamSubject)
class MarkSerializer(serializers.ModelSerializer):
    class Meta: model=m.Mark; fields="__all__"; read_only_fields=["tenant"]
    def validate(self,data):
        es=data.get("exam_subject") or (self.instance.exam_subject if self.instance else None)
        marks=data.get("marks_obtained", self.instance.marks_obtained if self.instance else None)
        if es is not None and marks is not None:
            if marks<0: raise serializers.ValidationError({"marks_obtained":"Marks cannot be negative."})
            if marks>es.max_marks: raise serializers.ValidationError({"marks_obtained":f"Marks cannot exceed maximum marks ({es.max_marks})."})
        return data
class StudentResultSerializer(serializers.ModelSerializer):
    student_name=serializers.CharField(source="student.full_name",read_only=True)
    admission_no=serializers.CharField(source="student.admission_no",read_only=True)
    exam_name=serializers.CharField(source="exam.name",read_only=True)
    class Meta: model=m.StudentResult; fields="__all__"; read_only_fields=["tenant"]
# --- Phase 4: LMS & Assignments ---
class CourseSpaceSerializer(serializers.ModelSerializer):
    subject_name=serializers.CharField(source="subject.name",read_only=True)
    teacher_name=serializers.CharField(source="teacher.full_name",read_only=True,default=None)
    modules_count=serializers.SerializerMethodField(); lessons_count=serializers.SerializerMethodField(); assignments_count=serializers.SerializerMethodField()
    def get_modules_count(self,obj):
        v=getattr(obj,"_modules_count",None); return v if v is not None else obj.modules.count()
    def get_lessons_count(self,obj):
        v=getattr(obj,"_lessons_count",None); return v if v is not None else m.Lesson.objects.filter(tenant=obj.tenant,module__course_space=obj).count()
    def get_assignments_count(self,obj):
        v=getattr(obj,"_assignments_count",None); return v if v is not None else obj.assignments.count()
    class Meta: model=m.CourseSpace; fields="__all__"; read_only_fields=["tenant"]
LearningModuleSerializer=s(m.LearningModule); LessonSerializer=s(m.Lesson)
class AssignmentSerializer(serializers.ModelSerializer):
    course_title=serializers.CharField(source="course_space.title",read_only=True)
    submission_count=serializers.SerializerMethodField(); graded_count=serializers.SerializerMethodField()
    def get_submission_count(self,obj):
        v=getattr(obj,"_submission_count",None); return v if v is not None else obj.submissions.count()
    def get_graded_count(self,obj):
        v=getattr(obj,"_graded_count",None); return v if v is not None else obj.submissions.filter(status="graded").count()
    class Meta: model=m.Assignment; fields="__all__"; read_only_fields=["tenant","created_by"]
class SubmissionSerializer(serializers.ModelSerializer):
    student_name=serializers.CharField(source="student.full_name",read_only=True)
    assignment_title=serializers.CharField(source="assignment.title",read_only=True)
    max_marks=serializers.DecimalField(source="assignment.max_marks",max_digits=6,decimal_places=2,read_only=True)
    class Meta: model=m.Submission; fields="__all__"; read_only_fields=["tenant","is_late","status","marks_obtained","feedback","graded_by","graded_at","submitted_at"]
class QuizSerializer(serializers.ModelSerializer):
    course_title=serializers.CharField(source="course_space.title",read_only=True)
    total_questions=serializers.IntegerField(read_only=True)
    class Meta: model=m.Quiz; fields="__all__"; read_only_fields=["tenant"]
class QuizQuestionSerializer(serializers.ModelSerializer):
    class Meta: model=m.QuizQuestion; fields="__all__"; read_only_fields=["tenant"]
class QuizQuestionStudentSerializer(serializers.ModelSerializer):
    """Student-facing: correct_option is NEVER exposed."""
    class Meta: model=m.QuizQuestion; fields=["id","tenant","quiz","question_text","options","order","created_at"]; read_only_fields=["tenant"]
class QuizAttemptSerializer(serializers.ModelSerializer):
    student_name=serializers.CharField(source="student.full_name",read_only=True)
    quiz_title=serializers.CharField(source="quiz.title",read_only=True)
    class Meta: model=m.QuizAttempt; fields="__all__"; read_only_fields=["tenant","score","total","percentage","submitted_at"]
# --- Phase 5: Operations ---
VehicleSerializer=s(m.Vehicle)
RouteStopSerializer=s(m.RouteStop)
class TransportRouteSerializer(serializers.ModelSerializer):
    stops=RouteStopSerializer(many=True,read_only=True)
    class Meta: model=m.TransportRoute; fields="__all__"; read_only_fields=["tenant"]
class TransportAllocationSerializer(serializers.ModelSerializer):
    student_name=serializers.CharField(source="student.full_name",read_only=True)
    route_name=serializers.CharField(source="route.name",read_only=True)
    vehicle_registration=serializers.CharField(source="vehicle.registration",read_only=True)
    class Meta: model=m.TransportAllocation; fields="__all__"; read_only_fields=["tenant"]
    def validate(self,data):
        vehicle=data.get("vehicle") or (self.instance.vehicle if self.instance else None)
        if vehicle is not None:
            view=self.context.get("view"); tenant=view.get_tenant() if view and hasattr(view,"get_tenant") else None
            qs=m.TransportAllocation.objects.filter(vehicle=vehicle)
            if tenant is not None: qs=qs.filter(tenant=tenant)
            if self.instance: qs=qs.exclude(pk=self.instance.pk)
            if qs.count()>=vehicle.capacity:
                raise serializers.ValidationError({"vehicle":f"Vehicle {vehicle.registration} is full (capacity {vehicle.capacity}); cannot allocate more students."})
        return data
class LibraryItemSerializer(serializers.ModelSerializer):
    copies_available=serializers.IntegerField(read_only=True)
    active_loans_count=serializers.IntegerField(read_only=True)
    class Meta: model=m.LibraryItem; fields="__all__"; read_only_fields=["tenant"]
class LoanSerializer(serializers.ModelSerializer):
    borrower_name=serializers.CharField(read_only=True)
    item_title=serializers.CharField(source="item.title",read_only=True)
    status=serializers.CharField(read_only=True)
    is_overdue=serializers.BooleanField(read_only=True)
    class Meta: model=m.Loan; fields="__all__"; read_only_fields=["tenant","fine_amount","return_date"]
    def validate(self,data):
        student=data.get("student", self.instance.student if self.instance else None)
        staff=data.get("staff", self.instance.staff if self.instance else None)
        if bool(student)==bool(staff):
            raise serializers.ValidationError("A loan needs exactly one borrower: a student or a staff member.")
        item=data.get("item") or (self.instance.item if self.instance else None)
        if self.instance is None and item is not None and item.copies_available<=0:
            raise serializers.ValidationError({"item":f"No copies of '{item.title}' are available to issue."})
        return data
class InventoryItemSerializer(serializers.ModelSerializer):
    is_low_stock=serializers.BooleanField(read_only=True)
    class Meta: model=m.InventoryItem; fields="__all__"; read_only_fields=["tenant","quantity"]
class StockMovementSerializer(serializers.ModelSerializer):
    item_name=serializers.CharField(source="item.name",read_only=True)
    class Meta: model=m.StockMovement; fields="__all__"; read_only_fields=["tenant","created_by"]
    def validate(self,data):
        item=data.get("item") or (self.instance.item if self.instance else None)
        if self.instance is None and item is not None and data.get("movement_type")=="out" and data.get("quantity") is not None and data["quantity"]>item.quantity:
            raise serializers.ValidationError({"quantity":f"Insufficient stock: only {item.quantity} {item.unit} of '{item.name}' available."})
        return data
HostelSerializer=s(m.Hostel)
class HostelRoomSerializer(serializers.ModelSerializer):
    occupancy=serializers.IntegerField(read_only=True)
    available_beds=serializers.IntegerField(read_only=True)
    hostel_name=serializers.CharField(source="hostel.name",read_only=True)
    class Meta: model=m.HostelRoom; fields="__all__"; read_only_fields=["tenant"]
class RoomAllocationSerializer(serializers.ModelSerializer):
    student_name=serializers.CharField(source="student.full_name",read_only=True)
    room_number=serializers.CharField(source="room.room_number",read_only=True)
    is_active=serializers.BooleanField(read_only=True)
    class Meta: model=m.RoomAllocation; fields="__all__"; read_only_fields=["tenant"]
    def validate(self,data):
        room=data.get("room") or (self.instance.room if self.instance else None)
        student=data.get("student") or (self.instance.student if self.instance else None)
        check_out=data.get("check_out", self.instance.check_out if self.instance else None)
        if check_out is None:
            view=self.context.get("view"); tenant=view.get_tenant() if view and hasattr(view,"get_tenant") else None
            if room is not None:
                qs=m.RoomAllocation.objects.filter(room=room,check_out__isnull=True)
                if tenant is not None: qs=qs.filter(tenant=tenant)
                if self.instance: qs=qs.exclude(pk=self.instance.pk)
                if qs.count()>=room.capacity:
                    raise serializers.ValidationError({"room":f"Room {room.room_number} is full (capacity {room.capacity})."})
            if student is not None:
                qs2=m.RoomAllocation.objects.filter(student=student,check_out__isnull=True)
                if tenant is not None: qs2=qs2.filter(tenant=tenant)
                if self.instance: qs2=qs2.exclude(pk=self.instance.pk)
                if qs2.exists():
                    raise serializers.ValidationError({"student":"Student already has an active hostel room allocation."})
        return data
CertificateTemplateSerializer=s(m.CertificateTemplate)
class IssuedCertificateSerializer(serializers.ModelSerializer):
    student_name=serializers.CharField(source="student.full_name",read_only=True)
    template_name=serializers.CharField(source="template.name",read_only=True)
    cert_type=serializers.CharField(source="template.cert_type",read_only=True)
    is_valid=serializers.BooleanField(read_only=True)
    class Meta: model=m.IssuedCertificate; fields="__all__"; read_only_fields=["tenant","serial_number","verification_code"]
# --- Phase 6: Governed Local AI Platform ---
AIQueryLogSerializer=s(m.AIQueryLog)
# --- Phase 7: Integrations & Mobile Readiness ---
def _mask_secrets(value):
    secret_words=("secret","password","passwd","token","api_key","apikey","api-key","auth","credential","private","client_secret")
    if isinstance(value,dict):
        out={}
        for k,v in value.items():
            out[k]="***" if any(w in str(k).lower() for w in secret_words) else _mask_secrets(v)
        return out
    if isinstance(value,list): return [_mask_secrets(v) for v in value]
    return value
class IntegrationConfigSerializer(serializers.ModelSerializer):
    class Meta: model=m.IntegrationConfig; fields="__all__"; read_only_fields=["tenant"]
    def to_representation(self,instance):
        data=super().to_representation(instance)
        data["config"]=_mask_secrets(data.get("config") or {})
        return data
class OutboundMessageSerializer(serializers.ModelSerializer):
    student_name=serializers.CharField(source="student.full_name",read_only=True,default=None)
    class Meta: model=m.OutboundMessage; fields="__all__"; read_only_fields=["tenant","subject","body","status","stub_note","dispatched_at"]
EventSerializer=s(m.Event)
class QRAttendanceSessionSerializer(serializers.ModelSerializer):
    section_name=serializers.SerializerMethodField()
    def get_section_name(self,obj): return f"{obj.section.grade.name} {obj.section.name}"
    class Meta: model=m.QRAttendanceSession; fields="__all__"; read_only_fields=["tenant","token","created_by"]
