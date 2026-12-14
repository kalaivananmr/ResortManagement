import { UserManager, WebStorageStateStore, type User } from 'oidc-client-ts'

// Production builds leave VITE_OIDC_AUTHORITY empty: Keycloak is then served by the same address under /auth,
// so one build works at whatever address the resort uses.
const authority = import.meta.env.VITE_OIDC_AUTHORITY || `${window.location.origin}/auth/realms/lakshmi-resort`

// Administrators: OIDC authorization-code flow with PKCE against Keycloak (spec B3.3), with the authenticator app.
export const userManager = new UserManager({
  authority,
  client_id: 'resort-web',
  redirect_uri: `${window.location.origin}/callback`,
  post_logout_redirect_uri: `${window.location.origin}/`,
  response_type: 'code',
  scope: 'openid profile email',
  userStore: new WebStorageStateStore({ store: window.localStorage }),
  automaticSilentRenew: true,
})

// 12 Dec 2026: other staff sign in with the application's own user name and password (no Keycloak).
const LOCAL_KEY = 'lr_staff_session'
type LocalSession = { token: string; expires: number }

function localSession(): LocalSession | null {
  try {
    const s = JSON.parse(window.localStorage.getItem(LOCAL_KEY) ?? 'null') as LocalSession | null
    if (s && s.expires > Date.now()) return s
  } catch { /* ignore a damaged entry */ }
  window.localStorage.removeItem(LOCAL_KEY)
  return null
}

export function setLocalSession(token: string, expiresInSeconds: number) {
  window.localStorage.setItem(LOCAL_KEY, JSON.stringify({ token, expires: Date.now() + expiresInSeconds * 1000 }))
}

/** The bearer token of whoever is signed in: a staff session, else the administrator's Keycloak token. */
export async function accessToken(): Promise<string | null> {
  const s = localSession()
  if (s) return s.token
  const u = await currentUser()
  return u?.access_token ?? null
}

export async function currentUser(): Promise<User | null> {
  const u = await userManager.getUser()
  return u && !u.expired ? u : null
}

export async function clearSignIn() {
  window.localStorage.removeItem(LOCAL_KEY)
  await userManager.removeUser()
}

export function signIn(returnTo = window.location.pathname) {
  return userManager.signinRedirect({ state: { returnTo } })
}

export async function signOut() {
  if (localSession()) {
    window.localStorage.removeItem(LOCAL_KEY)
    window.location.replace('/')
    return
  }
  return userManager.signoutRedirect()
}
