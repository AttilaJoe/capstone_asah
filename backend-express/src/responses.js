export const success = (message, data = null) => ({
  success: true, message, data,
});

export const error = (message, code, details = []) => ({
  success: false,
  message,
  error: { code, details: details ?? [] },
});
