"""Public error strings. None of these include paths, tokens, or storage keys."""

CAPACITY = "We're currently at capacity. Please try again later."
RATE_LIMIT = "Too many submissions from this network. Try again later."
ACCOUNT_RATE_LIMIT = "Your account has reached its hourly upload limit. Try again later."
AUTH_RATE_LIMIT = "Too many account attempts. Try again later."
SIGNUP_LIMIT = "Too many accounts have been created from this network."
VERIFY = "Submission could not be verified."
INTERRUPTED = "The analysis was interrupted. Submit the video again."
REVIEW_CODE_INTERRUPTED = (
    "The analysis could not be completed. Contact the administrator with your support reference."
)
UPLOAD_MISSING = "The upload was not found."
UPLOAD_MISMATCH = "The uploaded file does not match this submission."
UPLOAD_UNFINISHED = "The upload was not finished."
PROBE_READ = "That file could not be read as a video."
PROBE_CONTAINER = "That file is not a supported video."
PROBE_STREAM = "That file has no video stream."
PROBE_DURATION = "That video is longer than 30 minutes."
PROBE_DIMENSIONS = "That video's dimensions are not supported."
PROBE_SIZE = "That video is too large."
ANALYSIS_FAILED = "Analysis failed."
GAME_LANGUAGE_UNDETERMINED = "Game language could not be determined from the recording."
COACHING_FAILED = "Coaching preparation failed."
EXPIRED = "This review has expired."
SHARE_EXPIRED = (
    "This shared review link has expired. The review is no longer available "
    "through this sharing link."
)
BAD_EMAIL = "Enter an email address to receive a notice."
BAD_FILE = "Choose an MP4 or MOV video."
BAD_SIZE = "That video is too large."
BAD_NAME = "Display name is not valid."
BAD_ACCOUNT_EMAIL = "Enter a valid email address."
BAD_ACCOUNT_NAME = "Enter your name."
BAD_PASSWORD = "Password must be at least 8 characters."
BAD_PASSWORD_LONG = "That password is too long."
EMAIL_TAKEN = "An account with that email already exists."
BAD_LOGIN = "Email or password is wrong."
UNVERIFIED = "Confirm your email before logging in."
BAD_LINK = "That link is no longer valid."
ACCOUNTS_UNAVAILABLE = "Accounts are unavailable."
LOGIN_REQUIRED = "Log in to continue."
BAD_FEEDBACK = "Enter your feedback."
BAD_FEEDBACK_LONG = "Feedback must be 2000 characters or fewer."
PAYMENT_UNAVAILABLE = "Paid analysis is not available yet."
WORKER_CAPACITY_UNAVAILABLE = "Worker capacity can only be saved when the database is configured."
PAYMENT_WINDOW = "The payment window for this submission has closed."
PAYMENT_NOT_REQUIRED = "This submission does not require payment."
MAIL_FAILED = (
    "The confirmation email could not be sent. Brevo rejected this computer's "
    "address. Add it under authorized IPs, then try again."
)
CONTACT_REASON = "Choose a reason for contacting."
CONTACT_NAME_LONG = "That name is too long."
CONTACT_MESSAGE = "Enter a message."
CONTACT_MESSAGE_LONG = "That message is too long."
CONTACT_REFERENCE_LONG = "That review link is too long."
CONTACT_VERIFY = "Complete the check before sending."
CONTACT_RATE_LIMIT = "Too many messages from this network. Try again later."
CONTACT_UNAVAILABLE = "The contact form is unavailable right now."
CONTACT_MAIL_FAILED = "The message could not be sent. Try again later."
VOUCHER_INVALID = "That voucher code was not recognized."
VOUCHER_EXPIRED = "This voucher has expired."
VOUCHER_EXHAUSTED = "This voucher has already been used."
VOUCHER_REVOKED = "This voucher has been revoked."
VOUCHER_INACTIVE = "This voucher is not active."
VOUCHER_WRONG_SERVICE = "This voucher is not valid for this service."
VOUCHER_WRONG_SCOPE = "This voucher cannot be used for this type of submission."
VOUCHER_NOT_READY = "Confirm your email address before the voucher is used."
VOUCHER_WINDOW = "The time to use this voucher on this submission has passed. Start a new one."
VOUCHER_UNAVAILABLE = "Vouchers are not available right now."
VOUCHER_PENDING = "This submission is still checking a voucher code."
VOUCHER_CONFLICT = "This submission could not be authorized."


class RequestRejected(Exception):
    """A public request that must not create or queue a submission."""

    def __init__(self, status_code: int, detail: str, reason: str | None = None) -> None:
        self.status_code = status_code
        self.detail = detail
        self.reason = reason
        super().__init__(detail)
