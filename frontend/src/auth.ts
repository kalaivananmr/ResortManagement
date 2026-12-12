import { UserManager, WebStorageStateStore, type User } from 'oidc-client-ts'

// Production builds leave VITE_OIDC_AUTHORITY empty: Keycloak is then served by the same address under /auth,
// so one build works at whatever address the resort uses.
const authority = import.meta.env.VITE_OIDC_AUTHORITY || `${window.location.origin}/auth/realms/lakshmi-resort`

// OIDC authorization-code flow with PKCE against Keycloak (spec B3.3).
// Staff MFA (TOTP) is enforced on the identity provider's login page.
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

export async function currentUser(): Promise<User | null> {
  const u = await userManager.getUser()
  return u && !u.expired ? u : null
}

export function signIn(returnTo = window.location.pathname) {
  return userManager.signinRedirect({ state: { returnTo } })
}

export function signOut() {
  return userManager.signoutRedirect()
}
