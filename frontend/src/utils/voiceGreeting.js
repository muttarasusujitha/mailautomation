// The voice assistant addresses whoever is signed in, by first name.
export function firstName(user) {
  const name = String(user?.name || '').trim()
  return name ? name.split(/\s+/)[0] : ''
}

// "Done, Suji." for a named user; "Done." when the account has no name.
export function addressUser(word, user) {
  const name = firstName(user)
  return name ? `${word}, ${name}.` : `${word}.`
}

export function signedInUser() {
  try {
    return JSON.parse(sessionStorage.getItem('ts_auth') || 'null')
  } catch {
    return null
  }
}
