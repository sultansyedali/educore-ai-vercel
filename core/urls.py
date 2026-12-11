from django.urls import path, include
from rest_framework.routers import DefaultRouter
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from . import views as v
r=DefaultRouter()
r.register("tenants",v.TenantInfoViewSet,basename="tenants"); r.register("plans",v.PlanViewSet)
r.register("campuses",v.CampusViewSet); r.register("academic-years",v.AcademicYearViewSet); r.register("grades",v.GradeLevelViewSet)
r.register("sections",v.SectionViewSet); r.register("subjects",v.SubjectViewSet); r.register("staff",v.StaffViewSet)
r.register("students",v.StudentViewSet); r.register("guardians",v.GuardianViewSet); r.register("guardian-links",v.GuardianStudentLinkViewSet)
r.register("admissions",v.AdmissionViewSet); r.register("attendance-sessions",v.AttendanceSessionViewSet); r.register("attendance-records",v.AttendanceRecordViewSet)
r.register("fee-structures",v.FeeStructureViewSet); r.register("fee-items",v.FeeItemViewSet); r.register("invoices",v.InvoiceViewSet)
r.register("invoice-lines",v.InvoiceLineViewSet); r.register("payments",v.PaymentViewSet); r.register("receipts",v.ReceiptViewSet)
r.register("announcements",v.AnnouncementViewSet); r.register("audit-events",v.AuditEventViewSet)
r.register("rooms",v.RoomViewSet); r.register("teacher-availability",v.TeacherAvailabilityViewSet); r.register("timetable-slots",v.TimetableSlotViewSet)
r.register("salary-components",v.SalaryComponentViewSet); r.register("staff-salaries",v.StaffSalaryViewSet); r.register("payroll-periods",v.PayrollPeriodViewSet); r.register("payslips",v.PayslipViewSet)
r.register("grade-scales",v.GradeScaleViewSet); r.register("grade-bands",v.GradeBandViewSet); r.register("exams",v.ExamViewSet)
r.register("exam-subjects",v.ExamSubjectViewSet); r.register("marks",v.MarkViewSet); r.register("results",v.StudentResultViewSet)
r.register("course-spaces",v.CourseSpaceViewSet); r.register("modules",v.LearningModuleViewSet); r.register("lessons",v.LessonViewSet)
r.register("assignments",v.AssignmentViewSet); r.register("submissions",v.SubmissionViewSet); r.register("quizzes",v.QuizViewSet)
r.register("quiz-questions",v.QuizQuestionViewSet); r.register("quiz-attempts",v.QuizAttemptViewSet)
r.register("vehicles",v.VehicleViewSet); r.register("routes",v.TransportRouteViewSet); r.register("route-stops",v.RouteStopViewSet)
r.register("transport-allocations",v.TransportAllocationViewSet); r.register("library-items",v.LibraryItemViewSet); r.register("loans",v.LoanViewSet)
r.register("inventory-items",v.InventoryItemViewSet); r.register("stock-movements",v.StockMovementViewSet)
r.register("hostels",v.HostelViewSet); r.register("hostel-rooms",v.HostelRoomViewSet); r.register("room-allocations",v.RoomAllocationViewSet)
r.register("certificate-templates",v.CertificateTemplateViewSet); r.register("certificates",v.IssuedCertificateViewSet)
r.register("integrations/configs",v.IntegrationConfigViewSet); r.register("integrations/messages",v.OutboundMessageViewSet); r.register("events",v.EventViewSet); r.register("qr-attendance-sessions",v.QRAttendanceSessionViewSet)
urlpatterns=[path("",include(r.urls)),path("stats/",v.stats_view),path("operations/stats/",v.operations_stats),path("ai/ask/",v.ai_ask),path("integrations/send/",v.integration_send),path("qr-attendance/check-in/",v.qr_attendance_check_in),path("ai/insights/",v.ai_insights),path("ai/at-risk/",v.ai_at_risk),path("timetable/by-section/<int:section_id>/",v.timetable_by_section),path("lms/my-progress/",v.lms_my_progress),path("auth/login/",v.login_view),path("schema/",SpectacularAPIView.as_view(),name="schema"),path("docs/",SpectacularSwaggerView.as_view(url_name="schema"))]
