"""Validated Django forms for all EduPilot AI coaching workflows."""

import re
import uuid

from django import forms
from django.contrib.auth.forms import UserCreationForm

from .common import validate_http_url
from .models import (
    Announcement,
    Assignment,
    Batch,
    Enquiry,
    Exam,
    Holiday,
    Installment,
    Lesson,
    Member,
    Payment,
    Question,
    ScheduleSlot,
    Student,
    Submission,
)
from .uploads import validate_upload

PHONE_RE = r"^[6-9][0-9]{9}$"


def clean_optional_phone(value):
    value = (value or "").strip()
    if value and not re.fullmatch(PHONE_RE, value):
        raise forms.ValidationError("Enter a valid 10-digit Indian mobile number.")
    return value


class StudentForm(forms.ModelForm):
    phone = forms.RegexField(regex=PHONE_RE, label="Mobile (10 digits)")
    alt_phone = forms.CharField(
        required=False, max_length=15, label="Alternate mobile (optional)"
    )
    discount = forms.IntegerField(
        required=False, min_value=0, initial=0, label="Discount / Scholarship (₹)"
    )

    class Meta:
        model = Student
        fields = [
            "batch",
            "name",
            "phone",
            "parent_name",
            "alt_phone",
            "school_class",
            "address",
            "fee",
            "discount",
            "photo",
        ]

    def clean_alt_phone(self):
        return clean_optional_phone(self.cleaned_data.get("alt_phone"))

    def clean_discount(self):
        return self.cleaned_data.get("discount") or 0

    def clean_photo(self):
        return validate_upload(self.cleaned_data.get("photo"), kind="img")

    def clean(self):
        d = super().clean()
        fee = d.get("fee") or 0
        discount = d.get("discount") or 0
        if discount > fee:
            raise forms.ValidationError("Discount cannot exceed course fee.")
        return d


class BatchForm(forms.ModelForm):
    class Meta:
        model = Batch
        fields = ["name", "schedule", "teacher"]


class ScheduleSlotForm(forms.ModelForm):
    start_time = forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}))
    end_time = forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}))

    class Meta:
        model = ScheduleSlot
        fields = ["batch", "day", "start_time", "end_time", "room"]

    def clean(self):
        d = super().clean()
        if d.get("start_time") and d.get("end_time"):
            if d["end_time"] <= d["start_time"]:
                raise forms.ValidationError("End time must be after start time.")
        return d


class HolidayForm(forms.ModelForm):
    day = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    class Meta:
        model = Holiday
        fields = ["day", "title"]


class InstallmentForm(forms.ModelForm):
    due_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    class Meta:
        model = Installment
        fields = ["title", "amount", "due_date"]


class Pay(forms.ModelForm):
    token = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    method = forms.ChoiceField(choices=[(i, i) for i in ["Cash", "UPI", "Bank"]])
    amount = forms.IntegerField(
        min_value=1, max_value=2147483647, label="Amount received (₹)"
    )

    class Meta:
        model = Payment
        fields = ["student", "amount", "method", "token"]

    def validate_unique(self):
        exclude = set(self._get_validation_exclusions()) | {"token"}
        try:
            self.instance.validate_unique(exclude=exclude)
        except forms.ValidationError as e:
            self._update_errors(e)


class LessonForm(forms.ModelForm):
    class Meta:
        model = Lesson
        fields = ["batch", "title", "notes", "link", "attachment"]

    def clean_link(self):
        return validate_http_url(self.cleaned_data.get("link"))

    def clean_attachment(self):
        return validate_upload(self.cleaned_data.get("attachment"), kind="doc")


class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ["batch", "title", "body", "pinned"]


class AssignmentForm(forms.ModelForm):
    due_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    class Meta:
        model = Assignment
        fields = ["batch", "title", "instructions", "due_date", "attachment"]

    def clean_attachment(self):
        return validate_upload(self.cleaned_data.get("attachment"), kind="doc")


class SubmissionForm(forms.ModelForm):
    class Meta:
        model = Submission
        fields = ["note", "attachment"]

    def clean_attachment(self):
        return validate_upload(self.cleaned_data.get("attachment"), kind="doc")


class QuestionForm(forms.ModelForm):
    class Meta:
        model = Question
        fields = ["batch", "topic", "prompt", "a", "b", "c", "d", "key"]


class ExamForm(forms.ModelForm):
    exam_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))

    class Meta:
        model = Exam
        fields = [
            "batch",
            "title",
            "subject",
            "kind",
            "exam_date",
            "total_marks",
            "duration_minutes",
            "published",
            "questions",
        ]
        widgets = {"questions": forms.CheckboxSelectMultiple}


class EnquiryForm(forms.ModelForm):
    phone = forms.RegexField(regex=PHONE_RE, label="Mobile (10 digits)")
    follow_up_date = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    class Meta:
        model = Enquiry
        fields = [
            "name",
            "phone",
            "parent_name",
            "interested_batch",
            "source",
            "status",
            "follow_up_date",
            "notes",
        ]


class Account(UserCreationForm):
    email = forms.EmailField(required=False, label="Email (optional, for password reset)")
    role = forms.ChoiceField(choices=[(i, i) for i in ["Teacher", "Parent", "Student"]])
    child = forms.ModelChoiceField(
        queryset=Student.objects.none(),
        required=False,
        label="Linked student (parent or student login)",
    )

    class Meta(UserCreationForm.Meta):
        fields = ("username", "email")

    def clean(self):
        d = super().clean()
        if (d.get("role") == "Teacher") == bool(d.get("child")):
            raise forms.ValidationError(
                "Link one student for parent or student accounts only."
            )
        return d


class CsvImportForm(forms.Form):
    file = forms.FileField(label="CSV file (max 1 MB, up to 500 rows)")

    def clean_file(self):
        f = self.cleaned_data["file"]
        if not (f.name or "").lower().endswith(".csv"):
            raise forms.ValidationError("Upload a .csv file.")
        if f.size > 1024 * 1024:
            raise forms.ValidationError("CSV file must be 1 MB or smaller.")
        return f


STAFF_TASKS = [
    "Explain a doubt",
    "Draft 5 MCQs with answers",
    "Summarize notes",
    "Create a 7-day study plan",
]
STUDENT_TASKS = ["Explain a doubt"]


class Studio(forms.Form):
    task = forms.ChoiceField(choices=[(i, i) for i in STAFF_TASKS])
    language = forms.ChoiceField(choices=[("English", "English"), ("Hindi", "हिन्दी")])
    batch = forms.ModelChoiceField(
        queryset=Batch.objects.none(), required=False, label="Save draft for batch (optional)"
    )
    topic = forms.CharField(
        max_length=4000,
        widget=forms.Textarea,
        label="Topic or notes • omit personal information",
    )

    def __init__(self, *args, student_only=False, batches=None, **kwargs):
        super().__init__(*args, **kwargs)
        if student_only:
            self.fields["task"].choices = [(i, i) for i in STUDENT_TASKS]
            self.fields.pop("batch", None)
        elif batches is not None:
            self.fields["batch"].queryset = batches
