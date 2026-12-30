export default function({ parentElement, data, setStateValue }) {
  if (!data || parentElement.__sessionRequest === data.nonce) return;
  parentElement.__sessionRequest = data.nonce;
  const prefix = `mooccubex:${window.location.pathname}:`;
  const result = { nonce: data.nonce, token: null, registration_id: null, available: true };
  try {
    if (data.action === "clear") {
      sessionStorage.removeItem(prefix + "token");
      sessionStorage.removeItem(prefix + "registration");
    } else if (data.action === "write") {
      sessionStorage.setItem(prefix + "token", data.token);
      sessionStorage.removeItem(prefix + "registration");
    }
    let registration = sessionStorage.getItem(prefix + "registration");
    if (!registration) {
      registration = crypto.randomUUID();
      sessionStorage.setItem(prefix + "registration", registration);
    }
    result.token = sessionStorage.getItem(prefix + "token");
    result.registration_id = registration;
  } catch (_) {
    // Browsers may disable storage. Ordinary login still works in this case.
    result.available = false;
  }
  setStateValue("result", result);
}
