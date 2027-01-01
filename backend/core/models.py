from django.contrib.auth.models import User
from django.db import models as m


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

    def __str__(self):
        return self.user.username


class Batch(m.Model):
    org = m.ForeignKey(Institute, on_delete=m.CASCADE)
    name = m.CharField(max_length=65)
    schedule = m.CharField(max_length=100)
    teacher = m.ForeignKey(Member, null=True, blank=True, on_delete=m.SET_NULL)

    class Meta:
        unique_together = ["org", "name"]

    def __str__(self):
        return self.name


class Student(m.Model):
    batch = m.ForeignKey(Batch, on_delete=m.PROTECT)
    name = m.CharField(max_length=70)
    phone = m.CharField(max_length=15)
    fee = m.PositiveIntegerField(verbose_name="Course fee (₹)")
    admitted = m.DateField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} · #{self.pk}"


class Payment(m.Model):
    student = m.ForeignKey(Student, on_delete=m.PROTECT)
    amount = m.PositiveIntegerField()
    method = m.CharField(
        max_length=10, choices=[(i, i) for i in ["Cash", "UPI", "Bank", "Razorpay"]]
    )
    token = m.UUIDField(unique=True)
    by = m.ForeignKey(User, on_delete=m.PROTECT)
    created = m.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Receipt #{self.pk} · ₹{self.amount}"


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
    created = m.DateTimeField(auto_now_add=True)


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


class Answer(m.Model):
    student = m.ForeignKey(Student, on_delete=m.CASCADE)
    question = m.ForeignKey(Question, on_delete=m.CASCADE)
    choice = m.CharField(max_length=1)

    class Meta:
        unique_together = ["student", "question"]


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
