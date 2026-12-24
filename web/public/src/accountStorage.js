const REGISTERED_LOGIN_KEY = "s3-registered-account-login-seen";

export function hasSeenRegisteredAccountLogin() {
  try {
    return window.localStorage.getItem(REGISTERED_LOGIN_KEY) === "true";
  } catch {
    return false;
  }
}

export function rememberRegisteredAccountLogin() {
  try {
    window.localStorage.setItem(REGISTERED_LOGIN_KEY, "true");
  } catch {
    // The current session still works if local storage is unavailable.
  }
}
