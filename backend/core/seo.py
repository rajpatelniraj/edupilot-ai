"""Technical SEO helpers: Schema.org JSON-LD, per-page meta copy, and crawl controls."""

import json

from . import gateway

OG_IMAGE_WIDTH = 1344
OG_IMAGE_HEIGHT = 756

NOINDEX_PREFIXES = (
    "/app/",
    "/admin/",
    "/billing/",
    "/hooks/",
    "/receipt/",
    "/export/",
    "/password/",
    "/sessions/",
    "/file/",
    "/student/",
    "/batch/",
    "/lesson/",
    "/announcement/",
    "/assignment/",
    "/question/",
    "/exam/",
    "/enquiry/",
    "/schedule/",
    "/holiday/",
    "/account/",
    "/ai-draft/",
    "/api/",
    "/auth/",
    "/verify-email/",
    "/reset/",
    "/login/otp/",
)

LEGAL_DESCRIPTIONS = {
    "privacy": (
        "Read how EduPilot AI protects coaching institute data, isolates multi-tenant "
        "records, secures uploads, and handles student and parent privacy."
    ),
    "terms": (
        "Review EduPilot AI Terms of Service covering coaching institute accounts, "
        "subscription plans, acceptable use, data ownership, and platform responsibilities."
    ),
    "refund-policy": (
        "Understand EduPilot AI subscription cancellation, billing cycles, failed "
        "payment handling, and refund eligibility for coaching institute plans."
    ),
    "contact": (
        "Contact EduPilot AI support for coaching institute onboarding, billing help, "
        "technical assistance, or business inquiries."
    ),
}

LANDING_FAQS = [
    (
        "Do I need OpenAI, Gemini, or Razorpay API keys to use EduPilot AI?",
        (
            "No. Admissions, batches, attendance, manual fees (Cash/UPI/Bank), printable receipts, "
            "CSV exports, classroom notes, MCQs, and local AI Studio study tools all work out of "
            "the box without any paid keys."
        ),
    ),
    (
        "Is my coaching institute's data kept separate from other institutes?",
        (
            "Yes. Every query across students, batches, attendance, payments, receipts, notes, "
            "questions, and exports is strictly scoped to your institute ID and the logged-in user's role."
        ),
    ),
    (
        "Can Parents and Students have separate logins?",
        (
            "Yes. Institute Owners create separate Student and Parent accounts under Accounts and "
            "link them to the right learner. Parents get read-only practice visibility, while "
            "Students can submit each MCQ once."
        ),
    ),
    (
        "Does it work on mobile phones and dark mode?",
        (
            "Yes. EduPilot AI has a responsive mobile layout with a slide-out menu, a built-in "
            "Light / Dark theme toggle, and a web manifest so it behaves like a lightweight PWA."
        ),
    ),
    (
        "What happens if we reach the 30-student Trial limit?",
        (
            "New admissions are paused once the active plan's seat limit is reached, while all "
            "existing students, attendance, notes, receipts, and exports remain fully accessible. "
            "Upgrade from the Billing page when ready."
        ),
    ),
]


def build_landing_json_ld(site_url, business_name, support_email="", logo_url=""):
    """Return XSS-safe JSON-LD string for Organization, WebSite, SoftwareApplication, and FAQPage."""
    offers = [
        {
            "@type": "Offer",
            "name": "Free Trial (30 students)",
            "price": "0",
            "priceCurrency": "INR",
        }
    ]
    for plan_name, (price, seats) in gateway.PLANS.items():
        offers.append(
            {
                "@type": "Offer",
                "name": f"{plan_name} (up to {seats} students)",
                "price": str(price),
                "priceCurrency": "INR",
            }
        )

    org = {
        "@type": "Organization",
        "name": business_name,
        "url": site_url + "/",
    }
    if logo_url:
        org["logo"] = logo_url
    if support_email:
        org["email"] = support_email

    graph = [
        org,
        {
            "@type": "WebSite",
            "name": business_name,
            "url": site_url + "/",
            "inLanguage": ["en-IN", "hi-IN"],
        },
        {
            "@type": "SoftwareApplication",
            "name": business_name,
            "applicationCategory": "EducationalApplication",
            "operatingSystem": "Web, Android, iOS",
            "url": site_url + "/",
            "description": (
                "Coaching institute management software for Indian tuition centers: batches, "
                "admissions, daily attendance graphs, fees, Excel exports, receipts, exams, "
                "MCQs, and English / Hindi AI Studio."
            ),
            "offers": offers,
        },
        {
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": q,
                    "acceptedAnswer": {"@type": "Answer", "text": a},
                }
                for q, a in LANDING_FAQS
            ],
        },
    ]
    raw = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
    return raw.replace("</", "<\\/")
