from django.contrib.auth.models import User
from django.db import models as m

from .uploads import ASSIGNMENT_PATH, LESSON_PATH, PHOTO_PATH, SUBMISSION_PATH


class Institute(m.Model):
    name = m.CharField(max_length=90)
    enabled = m.BooleanField(default=True)
    plan = m.CharField(max_length=20, default="Trial")

    def __str__(self):
        return self.name


class Member(m.Model):
    user = m.OneToOneField(User, on_delete=m.CASCADE)
    org = m.ForeignKey(Institute, on_delete=m.CASCADE)
    role = m.CharField(
        max_length=12,
        choices=[(i, i) for i in ["Owner", "Teacher", "Parent", "Student"]],
    )
    child = m.ForeignKey("Student", null=True, blank=True, on_delete=m.CASCADE)
    email_verified = m.BooleanField(default=False)
    google_sub = m.CharField(max_length=80, blank=True, null=True, unique=True)
    firebase_uid = m.CharField(max_length=128, blank=True, null=True, unique=True)

    def __str__(self):
        return self.user.username


class EmailOTP(m.Model):
    PURPOSE = [("login", "Login"), ("verify", "Verify")]
    user = m.ForeignKey(User, on_delete=m.CASCADE)
    email = m.EmailField()
    code_hash = m.CharField(max_length=64)
    purpose = m.CharField(max_length=12, choices=PURPOSE, default="login")
    attempts = m.PositiveSmallIntegerField(default=0)
    used = m.BooleanField(default=False)
    created = m.DateTimeField(auto_now_add=True)
    expires_at = m.DateTimeField()

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return f"OTP #{self.pk} · {self.purpose} · {'used' if self.used else 'open'}"


class UserSession(m.Model):
    user = m.ForeignKey(User, on_delete=m.CASCADE, related_name="tracked_sessions")
    session_key = m.CharField(max_length=40, unique=True)
    device = m.CharField(max_length=80, default="Browser")
    ip = m.CharField(max_length=45, blank=True)
    created = m.DateTimeField(auto_now_add=True)
    last_seen = m.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-last_seen", "-pk"]

    def __str__(self):
        return f"{self.user.username} · {self.device}"


class GatewayConfig(m.Model):
    org = m.OneToOneField(Institute, on_delete=m.CASCADE, related_name="gateway_config")
    key_id = m.CharField(max_length=64, blank=True)
    key_secret_enc = m.TextField(blank=True)
    webhook_secret_enc = m.TextField(blank=True)
    updated_by = m.ForeignKey(User, null=True, blank=True, on_delete=m.SET_NULL)
    updated_at = m.DateTimeField(auto_now=True)

    def key_id_masked(self):
        if not self.key_id:
            return ""
        if len(self.key_id) <= 10:
            return "***"
        return self.key_id[:9] + "…" + self.key_id[-4:]

    def is_complete(self):
        return bool(self.key_id and self.key_secret_enc and self.webhook_secret_enc)

    def __str__(self):
        return f"GatewayConfig #{self.org_id}"


class Batch(m.Model):
    org = m.ForeignKey(Institute, on_delete=m.CASCADE)
    name = m.CharField(max_length=65)
    schedule = m.CharField(max_length=100)
    teacher = m.ForeignKey(Member, null=True, blank=True, on_delete=m.SET_NULL)

    class Meta:
        unique_together = ["org", "name"]

    def __str__(self):
        return self.name


DAYS = [
    (0, "Mon"),
    (1, "Tue"),
    (2, "Wed"),
    (3, "Thu"),
    (4, "Fri"),
    (5, "Sat"),
    (6, "Sun"),
]


class ScheduleSlot(m.Model):
    org = m.ForeignKey(Institute, on_delete=m.CASCADE)
    batch = m.ForeignKey(Batch, on_delete=m.CASCADE, related_name="slots")
    day = m.PositiveSmallIntegerField(choices=DAYS)
    start_time = m.TimeField()
    end_time = m.TimeField()
    room = m.CharField(max_length=50, blank=True)

    class Meta:
        ordering = ["day", "start_time"]

    def __str__(self):
        return f"{self.batch} · {self.get_day_display()} {self.start_time:%H:%M}"


class Holiday(m.Model):
    org = m.ForeignKey(Institute, on_delete=m.CASCADE)
    day = m.DateField()
    title = m.CharField(max_length=80)

    class Meta:
        unique_together = ["org", "day"]
        ordering = ["-day"]

    def __str__(self):
        return f"{self.day} · {self.title}"


class Student(m.Model):
    batch = m.ForeignKey(Batch, on_delete=m.PROTECT)
    name = m.CharField(max_length=70)
    phone = m.CharField(max_length=15)
    parent_name = m.CharField(max_length=70, blank=True)
    alt_phone = m.CharField(max_length=15, blank=True)
    school_class = m.CharField(max_length=60, blank=True, verbose_name="School / Class")
    address = m.CharField(max_length=200, blank=True)
    photo = m.FileField(upload_to=PHOTO_PATH, blank=True)
    fee = m.PositiveIntegerField(verbose_name="Course fee (₹)")
    discount = m.PositiveIntegerField(default=0, verbose_name="Discount / Scholarship (₹)")
    archived = m.BooleanField(default=False)
    admitted = m.DateField(auto_now_add=True)

    def net_fee(self):
        return max(0, self.fee - self.discount)

    def __str__(self):
        return f"{self.name} · #{self.pk}"


class Installment(m.Model):
    student = m.ForeignKey(Student, on_delete=m.CASCADE, related_name="installments")
    title = m.CharField(max_length=60)
    amount = m.PositiveIntegerField(verbose_name="Amount (₹)")
    due_date = m.DateField()

    class Meta:
        ordering = ["due_date", "pk"]

    def __str__(self):
        return f"{self.student.name} · {self.title} (₹{self.amount})"


class Payment(m.Model):
    student = m.ForeignKey(Student, on_delete=m.PROTECT)
    amount = m.PositiveIntegerField()
    method = m.CharField(
        max_length=10, choices=[(i, i) for i in ["Cash", "UPI", "Bank", "Razorpay"]]
    )
    token = m.UUIDField(unique=True)
    invoice_no = m.CharField(max_length=32, blank=True, db_index=True)
    by = m.ForeignKey(User, on_delete=m.PROTECT)
    created = m.DateTimeField(auto_now_add=True)
    voided = m.BooleanField(default=False)
    void_reason = m.CharField(max_length=160, blank=True)
    voided_by = m.ForeignKey(
        User, null=True, blank=True, on_delete=m.PROTECT, related_name="voided_payments"
    )
    voided_at = m.DateTimeField(null=True, blank=True)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.invoice_no:
            code = f"INV-{self.student.batch.org_id}-{self.pk:05d}"
            type(self).objects.filter(pk=self.pk).update(invoice_no=code)
            self.invoice_no = code

    def __str__(self):
        return f"{self.invoice_no or f'Receipt #{self.pk}'} · ₹{self.amount}"


class Attendance(m.Model):
    student = m.ForeignKey(Student, on_delete=m.CASCADE)
    day = m.DateField()
    present = m.BooleanField()

    class Meta:
        unique_together = ["student", "day"]


class Lesson(m.Model):
    batch = m.ForeignKey(Batch, on_delete=m.CASCADE)
    title = m.CharField(max_length=100)
    notes = m.TextField(max_length=6000)
    attachment = m.FileField(upload_to=LESSON_PATH, blank=True)
    link = m.URLField(max_length=300, blank=True, verbose_name="Video / Resource link")
    created = m.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class Announcement(m.Model):
    org = m.ForeignKey(Institute, on_delete=m.CASCADE)
    batch = m.ForeignKey(
        Batch, null=True, blank=True, on_delete=m.CASCADE, help_text="Blank = all batches"
    )
    title = m.CharField(max_length=100)
    body = m.TextField(max_length=1500)
    pinned = m.BooleanField(default=False)
    by = m.ForeignKey(User, on_delete=m.PROTECT)
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pinned", "-pk"]

    def __str__(self):
        return self.title


class Assignment(m.Model):
    batch = m.ForeignKey(Batch, on_delete=m.CASCADE)
    title = m.CharField(max_length=100)
    instructions = m.TextField(max_length=3000)
    due_date = m.DateField()
    attachment = m.FileField(upload_to=ASSIGNMENT_PATH, blank=True)
    by = m.ForeignKey(User, on_delete=m.PROTECT)
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return self.title


class Submission(m.Model):
    assignment = m.ForeignKey(
        Assignment, on_delete=m.CASCADE, related_name="submissions"
    )
    student = m.ForeignKey(Student, on_delete=m.CASCADE)
    note = m.TextField(max_length=1500, blank=True)
    attachment = m.FileField(upload_to=SUBMISSION_PATH, blank=True)
    submitted_at = m.DateTimeField(auto_now_add=True)
    grade = m.CharField(max_length=20, blank=True)
    feedback = m.CharField(max_length=300, blank=True)

    class Meta:
        unique_together = ["assignment", "student"]

    def __str__(self):
        return f"{self.student.name} · {self.assignment.title}"


class Question(m.Model):
    batch = m.ForeignKey(Batch, on_delete=m.CASCADE)
    topic = m.CharField(max_length=70)
    prompt = m.TextField(max_length=1000)
    a = m.CharField(max_length=200)
    b = m.CharField(max_length=200)
    c = m.CharField(max_length=200)
    d = m.CharField(max_length=200)
    key = m.CharField(max_length=1, choices=[(i, i) for i in "ABCD"])

    def options(self):
        return zip("ABCD", [self.a, self.b, self.c, self.d])

    def __str__(self):
        return f"{self.topic}: {self.prompt[:40]}"


class Answer(m.Model):
    student = m.ForeignKey(Student, on_delete=m.CASCADE)
    question = m.ForeignKey(Question, on_delete=m.CASCADE)
    choice = m.CharField(max_length=1)

    class Meta:
        unique_together = ["student", "question"]


class Exam(m.Model):
    org = m.ForeignKey(Institute, on_delete=m.CASCADE)
    batch = m.ForeignKey(Batch, on_delete=m.CASCADE)
    title = m.CharField(max_length=100)
    kind = m.CharField(
        max_length=10,
        choices=[("Offline", "Offline"), ("Online", "Online")],
        default="Offline",
    )
    subject = m.CharField(max_length=60, blank=True)
    exam_date = m.DateField()
    total_marks = m.PositiveIntegerField(default=100)
    duration_minutes = m.PositiveIntegerField(default=30)
    published = m.BooleanField(default=True)
    questions = m.ManyToManyField(Question, blank=True)
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-exam_date", "-pk"]

    def __str__(self):
        return f"{self.title} ({self.batch})"


class ExamResult(m.Model):
    exam = m.ForeignKey(Exam, on_delete=m.CASCADE, related_name="results")
    student = m.ForeignKey(Student, on_delete=m.CASCADE)
    marks = m.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    remarks = m.CharField(max_length=200, blank=True)
    started_at = m.DateTimeField(null=True, blank=True)
    submitted_at = m.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ["exam", "student"]

    def __str__(self):
        return f"{self.student.name} · {self.exam.title}: {self.marks}"


class Enquiry(m.Model):
    STATUS = [(i, i) for i in ["New", "Follow-up", "Converted", "Closed"]]
    org = m.ForeignKey(Institute, on_delete=m.CASCADE)
    name = m.CharField(max_length=70)
    phone = m.CharField(max_length=15)
    parent_name = m.CharField(max_length=70, blank=True)
    interested_batch = m.ForeignKey(
        Batch, null=True, blank=True, on_delete=m.SET_NULL
    )
    source = m.CharField(max_length=40, blank=True, verbose_name="Source (Walk-in / Call)")
    status = m.CharField(max_length=15, choices=STATUS, default="New")
    follow_up_date = m.DateField(null=True, blank=True)
    notes = m.TextField(max_length=1000, blank=True)
    converted_student = m.ForeignKey(
        Student, null=True, blank=True, on_delete=m.SET_NULL
    )
    by = m.ForeignKey(User, on_delete=m.PROTECT)
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return f"{self.name} · {self.status}"


class AIDraft(m.Model):
    STATUS = [(i, i) for i in ["queued", "running", "done", "failed"]]
    org = m.ForeignKey(Institute, on_delete=m.CASCADE)
    batch = m.ForeignKey(Batch, null=True, blank=True, on_delete=m.SET_NULL)
    by = m.ForeignKey(User, on_delete=m.PROTECT)
    task = m.CharField(max_length=40)
    language = m.CharField(max_length=15)
    source_text = m.TextField(max_length=4000)
    output = m.TextField(max_length=10000, blank=True)
    status = m.CharField(max_length=12, choices=STATUS, default="done")
    error = m.CharField(max_length=200, blank=True)
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return f"{self.task} ({self.language}) · #{self.pk}"


class Hit(m.Model):
    key = m.CharField(max_length=100, db_index=True)
    time = m.DateTimeField(auto_now_add=True)


class Checkout(m.Model):
    org = m.ForeignKey(Institute, on_delete=m.PROTECT)
    student = m.ForeignKey(Student, null=True, on_delete=m.PROTECT)
    actor = m.ForeignKey(User, on_delete=m.PROTECT)
    reference = m.UUIDField(unique=True)
    remote = m.CharField(max_length=90, unique=True, null=True)
    url = m.URLField(blank=True)
    plan = m.CharField(max_length=30, blank=True)
    plan_id = m.CharField(max_length=80, blank=True)
    amount = m.PositiveIntegerField()
    status = m.CharField(max_length=32, default="creating")
    created = m.DateTimeField(auto_now_add=True)
    until = m.DateTimeField(null=True)
    receipt = m.OneToOneField(Payment, null=True, on_delete=m.PROTECT)
    cancel_pending = m.BooleanField(default=False)


class Delivery(m.Model):
    student = m.ForeignKey(Student, on_delete=m.PROTECT)
    channel = m.CharField(max_length=15)
    kind = m.CharField(max_length=15, default="fee")
    actor = m.ForeignKey(User, on_delete=m.PROTECT)
    created = m.DateTimeField(auto_now_add=True)
    remote = m.CharField(max_length=80, blank=True)
    state = m.CharField(max_length=30, default="pending")
    token = m.UUIDField(unique=True)


class Consent(m.Model):
    student = m.ForeignKey(Student, on_delete=m.CASCADE)
    channel = m.CharField(max_length=15)
    allowed = m.BooleanField()
    actor = m.ForeignKey(User, on_delete=m.PROTECT)
    created = m.DateTimeField(auto_now_add=True)
    phone = m.CharField(max_length=15)


class Event(m.Model):
    org = m.ForeignKey(Institute, on_delete=m.PROTECT)
    label = m.CharField(max_length=128)
    actor = m.ForeignKey(User, on_delete=m.PROTECT, null=True)
    created = m.DateTimeField(auto_now_add=True)
