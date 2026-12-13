"""Central constants used across models, services, and routes."""

PRIORITY_LOW = "Low"
PRIORITY_MEDIUM = "Medium"
PRIORITY_HIGH = "High"
PRIORITIES = (PRIORITY_LOW, PRIORITY_MEDIUM, PRIORITY_HIGH)

STATUS_PENDING = "Pending"
STATUS_IN_PROGRESS = "In Progress"
STATUS_COMPLETED = "Completed"
STATUSES = (STATUS_PENDING, STATUS_IN_PROGRESS, STATUS_COMPLETED)

TASK_FILTERS = ("All", *STATUSES, "Overdue")
TASKS_PER_PAGE = 12

# Outcomes recorded for automatic deadline reminders.
REMINDER_SENT = "sent"
REMINDER_CONSOLE = "console"
REMINDER_FAILED = "failed"
# A reminder with one of these outcomes counts as delivered, so a later run for
# the same due date will not email the student again.
REMINDER_DONE_STATUSES = (REMINDER_SENT, REMINDER_CONSOLE)

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".doc",
    ".docx",
    ".ppt",
    ".pptx",
    ".txt",
    ".md",
    ".xls",
    ".xlsx",
    ".png",
    ".jpg",
    ".jpeg",
}

ALLOWED_MIME_TYPES = {
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "text/plain",
    "text/markdown",
    "image/png",
    "image/jpeg",
    "application/octet-stream",
}
