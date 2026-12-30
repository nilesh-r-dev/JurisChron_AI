// Only ordinary signed-out visits can see the public introduction.
// Recovery and callback errors must go straight to the existing auth screens.
export function initialEntranceView({callbackRequested, recoveryRequested, pendingRecovery, pendingSignup, pathname = '/'}) {
  return callbackRequested || recoveryRequested || pendingRecovery || pendingSignup || pathname !== '/' ? 'login' : null
}
export function showPublicEntrance({session, recovery, authView, authNotice, resetMessage}) {
  return !session && !recovery && !authView && !authNotice && !resetMessage
}


// The storage check is only a visual optimization, never authentication.
// If storage is blocked or a session exists, keep the normal restore screen.
export function canShowEarlyEntrance({authView, session, recovery, authNotice, resetMessage, storedSession}) {
  return storedSession === false && showPublicEntrance({authView, session, recovery, authNotice, resetMessage})
}
export function hasStoredSession(storage) {
  try { return storage.getItem('jc-cloud-auth-v1') !== null } catch { return true }
}
