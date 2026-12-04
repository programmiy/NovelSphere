import { cyberSound } from './fx/sound';

export interface ConfirmOptions {
  title: string;
  message: string;
  confirmText?: string;
  cancelText?: string;
  danger?: boolean;
}

export interface ConfirmChoice {
  value: string;
  label: string;
  variant?: 'primary' | 'amber' | 'danger' | 'cyber';
}

export interface ChoiceOptions {
  title: string;
  message: string;
  cancelText?: string;
  danger?: boolean;
  choices: ConfirmChoice[];
}

type ConfirmDialogState =
  | {
      mode: 'ask';
      title: string;
      message: string;
      confirmText: string;
      cancelText: string;
      danger: boolean;
      resolve: (ok: boolean) => void;
    }
  | {
      mode: 'choose';
      title: string;
      message: string;
      cancelText: string;
      danger: boolean;
      choices: ConfirmChoice[];
      resolve: (val: string | null) => void;
    };

class ConfirmStore {
  current = $state<ConfirmDialogState | null>(null);

  ask(opts: ConfirmOptions): Promise<boolean> {
    cyberSound.play(opts.danger ? 'warning' : 'pulse');
    return new Promise<boolean>((resolve) => {
      this.current = {
        mode: 'ask',
        title: opts.title,
        message: opts.message,
        confirmText: opts.confirmText ?? '확인',
        cancelText: opts.cancelText ?? '취소',
        danger: opts.danger ?? false,
        resolve,
      };
    });
  }

  choose(opts: ChoiceOptions): Promise<string | null> {
    cyberSound.play(opts.danger ? 'warning' : 'pulse');
    return new Promise<string | null>((resolve) => {
      this.current = {
        mode: 'choose',
        title: opts.title,
        message: opts.message,
        cancelText: opts.cancelText ?? '취소',
        danger: opts.danger ?? false,
        choices: opts.choices,
        resolve,
      };
    });
  }

  finish(returnValue: string) {
    const cur = this.current;
    this.current = null;
    if (!cur) return;
    if (cur.mode === 'ask') {
      cur.resolve(returnValue === 'confirm');
    } else {
      cur.resolve(returnValue && returnValue !== 'cancel' ? returnValue : null);
    }
  }
}

export const confirmStore = new ConfirmStore();
