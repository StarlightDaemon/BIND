// Rules for a new password. The server checks the same rules, and also
// refuses passwords on its list of commonly used passwords.
export const PASSWORD_MIN_LENGTH = 12;
export const PASSWORD_MAX_LENGTH = 256;

export const PASSWORD_HINT =
  '12 to 256 characters. Do not use a common password or your user name. A few unrelated words make a good one.';

// Returns a message saying what to change, or '' when the password is fine.
export function checkNewPassword(password: string, username = ''): string {
  // Count characters as the server does (a character outside the basic
  // range is one character, not two).
  const length = Array.from(password).length;
  if (length < PASSWORD_MIN_LENGTH) return `Use at least ${PASSWORD_MIN_LENGTH} characters.`;
  if (length > PASSWORD_MAX_LENGTH) return `Use at most ${PASSWORD_MAX_LENGTH} characters.`;
  if (username && password.toLowerCase().includes(username.toLowerCase())) {
    return 'The password must not contain the user name. Choose another.';
  }
  return '';
}
