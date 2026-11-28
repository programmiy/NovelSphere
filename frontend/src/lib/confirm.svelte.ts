import { cyberSound } from './fx/sound';

export interface ConfirmOptions {
  title: string;
  message: string;
  confirmText?: string;
  cancelText?: string;
  danger?: boolean;
}

class ConfirmStore {
  current = $state<(ConfirmOptions & { resolve: (ok: boolean) => void }) | null>(null);

  ask(opts: ConfirmOptions): Promise<boolean> {
    cyberSound.play(opts.danger ? 'warning' : 'pulse');
    return new Promise<boolean>((resolve) => {
      this.current = {
        confirmText: opts.confirmText ?? '확인',
        cancelText: opts.cancelText ?? '취소',
        danger: opts.danger ?? false,
        ...opts,
        resolve,
      };
    });
  }

  finish(result: boolean) {
    const cur = this.current;
    this.current = null;
    cur?.resolve(result);
  }
}

export const confirmStore = new ConfirmStore();
