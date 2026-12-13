"""Flask-WTF forms: validation and CSRF protection for every state-changing request."""
import re
from datetime import date

from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileRequired
from wtforms import (PasswordField, DateField, SelectField, SelectMultipleField, StringField, SubmitField,
                     TextAreaField, BooleanField, ValidationError)
from wtforms.validators import DataRequired, EqualTo, Length, Optional

from .models import APPLICATION_STATUSES
from .services.taxonomy import EXPERIENCE_LEVELS, ROLE_CATEGORIES, UNSPECIFIED
from .utils.text import safe_http_url


def _http_url(form, field):
    if field.data and not safe_http_url(field.data):
        raise ValidationError("Enter a full web address starting with http:// or https://")


class CsrfOnlyForm(FlaskForm):
    """Used for POST-only actions (delete, load demo...) that just need CSRF validation."""


class UploadForm(FlaskForm):
    file = FileField("CSV file", validators=[FileRequired("Choose a CSV file to upload.")])


class ApplicationForm(FlaskForm):
    company = StringField("Company", validators=[DataRequired("Company is required."), Length(max=200)])
    job_title = StringField("Job title", validators=[DataRequired("Job title is required."), Length(max=200)])
    status = SelectField("Status", choices=[(s, s) for s in APPLICATION_STATUSES], default="Wishlist")
    application_date = DateField("Application date", validators=[Optional()])
    follow_up_date = DateField("Next follow-up date", validators=[Optional()])
    job_url = StringField("Job URL", validators=[Optional(), Length(max=500), _http_url])
    notes = TextAreaField("Notes", validators=[Optional(), Length(max=5000)])
    submit = SubmitField("Save application")

    def validate_application_date(self, field):
        if field.data and field.data > date.today() and self.status.data != "Wishlist":
            raise ValidationError("Application date cannot be in the future for an application already sent.")

    def validate_follow_up_date(self, field):
        if field.data and self.application_date.data and field.data < self.application_date.data:
            raise ValidationError("Follow-up date cannot be earlier than the application date.")


class ProfileForm(FlaskForm):
    name = StringField("Name (optional)", validators=[Optional(), Length(max=120)])
    skills = TextAreaField("Your technical skills", validators=[DataRequired("Enter at least one skill."), Length(max=2000)],
                           description="Comma-separated, e.g. Python, SQL, Pandas, Power BI")
    roles = SelectMultipleField("Preferred job roles", choices=[(r, r) for r in ROLE_CATEGORIES if r != "Other"],
                                validators=[Optional()])
    location = StringField("Preferred location", validators=[Optional(), Length(max=120)])
    experience = SelectField("Experience level", choices=[(UNSPECIFIED, "Not specified")] + [(e, e) for e in EXPERIENCE_LEVELS],
                             default=UNSPECIFIED)
    only_preferences = BooleanField("Only show postings that match my role, location and level preferences")
    submit = SubmitField("Save profile and rank postings")


class ClearDataForm(FlaskForm):
    confirm = StringField("Type DELETE to confirm", validators=[DataRequired()])

    def validate_confirm(self, field):
        if (field.data or "").strip() != "DELETE":
            raise ValidationError("Type DELETE (capitals) to confirm.")


_EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")


def _email(form, field):
    value = (field.data or "").strip()
    if len(value) > 254 or not _EMAIL.match(value):
        raise ValidationError("Enter a valid email address.")


def _strong_password(form, field):
    value = field.data or ""
    if len(value) < 10:
        raise ValidationError("Use at least 10 characters.")
    if not (re.search(r"[A-Za-z]", value) and re.search(r"[0-9]", value)):
        raise ValidationError("Include at least one letter and one number.")
    email = (getattr(form, "email", None).data or "").strip().lower() if hasattr(form, "email") else ""
    if email and value.lower() in (email, email.split("@")[0]):
        raise ValidationError("The password must not be your email address.")


class RegisterForm(FlaskForm):
    name = StringField("Name (optional)", validators=[Optional(), Length(max=120)])
    email = StringField("Email", validators=[DataRequired("Email is required."), _email])
    password = PasswordField("Password", validators=[DataRequired("Password is required."), _strong_password, Length(max=128)])
    confirm = PasswordField("Confirm password", validators=[DataRequired("Confirm your password."), EqualTo("password", "Passwords do not match.")])
    submit = SubmitField("Create account")


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired("Email is required."), Length(max=254)])
    password = PasswordField("Password", validators=[DataRequired("Password is required."), Length(max=128)])
    submit = SubmitField("Sign in")
