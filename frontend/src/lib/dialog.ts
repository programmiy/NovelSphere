/**
 * Native <dialog> action enforcing Modern Web Guidance:
 * - Resets dialog.returnValue = '' on close to prevent stale action values
 * - Provides pointerdown+pointerup light-dismiss fallback when `closedby` is unsupported
 */
export function cyberDialog(
  dialog: HTMLDialogElement,
  options: { lightDismiss?: boolean; onClose?: (returnValue: string) => void } = {}
) {
  let lightDismiss = options.lightDismiss ?? true;
  let onClose = options.onClose;
  let pressedOutside = false;

  const isOutside = (e: PointerEvent) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };

  const handleClose = () => {
    const val = dialog.returnValue;
    dialog.returnValue = '';
    onClose?.(val);
  };

  const handlePointerDown = (e: PointerEvent) => {
    if (!lightDismiss || 'closedBy' in HTMLDialogElement.prototype) return;
    pressedOutside = isOutside(e);
  };

  const handlePointerUp = (e: PointerEvent) => {
    if (!lightDismiss || 'closedBy' in HTMLDialogElement.prototype) return;
    if (pressedOutside && isOutside(e) && dialog.open) {
      dialog.close();
    }
    pressedOutside = false;
  };

  dialog.addEventListener('close', handleClose);
  dialog.addEventListener('pointerdown', handlePointerDown);
  dialog.addEventListener('pointerup', handlePointerUp);

  return {
    update(next: { lightDismiss?: boolean; onClose?: (returnValue: string) => void }) {
      lightDismiss = next.lightDismiss ?? true;
      onClose = next.onClose;
    },
    destroy() {
      dialog.removeEventListener('close', handleClose);
      dialog.removeEventListener('pointerdown', handlePointerDown);
      dialog.removeEventListener('pointerup', handlePointerUp);
    },
  };
}
