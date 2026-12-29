// Only ordinary signed-out visits can see the public introduction.
// Recovery and callback errors must go straight to the existing auth screens.
export function initialEntranceView({callbackRequested, recoveryRequested, pendingRecovery, pendingSignup, pathname = '/'}) {
  return callbackRequested || recoveryRequested || pendingRecovery || pendingSignup || pathname !== '/' ? 'login' : null
}
export function showPublicEntrance({session, recovery, authView, authNotice, resetMessage}) {
  return !session && !recovery && !authView && !authNotice && !resetMessage
}
