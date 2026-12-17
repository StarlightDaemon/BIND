import { type ReactNode, useState } from 'react';
import { Modal } from '@mantine/core';
import { BUTTON_PRIMARY, BUTTON_ROW, BUTTON_SECONDARY, TEXT, disabledStyle } from './formStyles';

interface ConfirmDialogProps {
  opened:       boolean;
  title:        string;
  children:     ReactNode;
  confirmLabel: string;
  onCancel:     () => void;
  onConfirm:    () => Promise<void>;
}

// A yes-or-no question before an action that cannot be undone.
export function ConfirmDialog({ opened, title, children, confirmLabel, onCancel, onConfirm }: ConfirmDialogProps) {
  const [busy, setBusy] = useState(false);

  const confirm = async () => {
    setBusy(true);
    try {
      await onConfirm();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal opened={opened} onClose={onCancel} title={title} centered size="sm" withinPortal={false}>
      <div style={TEXT}>{children}</div>
      <div style={BUTTON_ROW}>
        <button type="button" style={BUTTON_SECONDARY} onClick={onCancel} data-autofocus>Cancel</button>
        <button
          type="button"
          disabled={busy}
          onClick={() => { void confirm(); }}
          style={disabledStyle(
            { ...BUTTON_PRIMARY, background: 'var(--fujin-status-danger)', borderColor: 'var(--fujin-status-danger)' },
            busy,
          )}
        >
          {busy ? 'Working…' : confirmLabel}
        </button>
      </div>
    </Modal>
  );
}
