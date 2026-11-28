import { cyberSound } from './fx/sound';

export type ToastType = 'info' | 'success' | 'warning' | 'error';

export interface ToastItem {
  id: number;
  message: string;
  type: ToastType;
}

class ToastStore {
  items = $state<ToastItem[]>([]);
  private nextId = 1;

  show(message: string, type: ToastType = 'info', durationMs = 3400) {
    const id = this.nextId++;
    this.items = [...this.items.slice(-4), { id, message, type }];
    if (type === 'success') cyberSound.play('success');
    else if (type === 'error' || type === 'warning') cyberSound.play('warning');
    else cyberSound.play('pulse');

    setTimeout(() => {
      this.dismiss(id);
    }, durationMs);
  }

  dismiss(id: number) {
    this.items = this.items.filter((t) => t.id !== id);
  }
}

export const toast = new ToastStore();
