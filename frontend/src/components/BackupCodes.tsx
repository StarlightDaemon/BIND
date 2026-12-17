import { useState } from 'react';
import { BUTTON_PRIMARY, BUTTON_ROW, BUTTON_SECONDARY, PANEL, TEXT } from './formStyles';

interface BackupCodesProps {
  codes:  string[];
  onDone: () => void;
}

function asText(codes: string[]): string {
  return [
    'BIND backup codes for two-step sign-in',
    'Each code works once. Use one when you cannot use your authenticator app.',
    '',
    ...codes,
    '',
  ].join('\n');
}

// Copies text. The clipboard API needs HTTPS (or localhost); on a plain
// http:// address on the home network the older copy command is used.
async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall through */ }
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  }
  document.body.removeChild(area);
  return ok;
}

// The ten backup codes, shown once after turning on two-step sign-in or
// asking for new ones.
export function BackupCodes({ codes, onDone }: BackupCodesProps) {
  const [copyState, setCopyState] = useState('');

  const copy = async () => {
    const ok = await copyText(asText(codes));
    setCopyState(ok ? 'Copied.' : 'Could not copy. Select the codes and copy them by hand.');
  };

  const download = () => {
    const url = URL.createObjectURL(new Blob([asText(codes)], { type: 'text/plain' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'bind-backup-codes.txt';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <div style={{ ...PANEL, borderColor: 'var(--fujin-status-warning)' }} aria-labelledby="backup-codes-title" role="region">
      <h3 id="backup-codes-title" style={{ margin: '0 0 8px', fontSize: 14, color: 'var(--fujin-text-primary)' }}>
        Your backup codes
      </h3>
      <p style={{ ...TEXT, color: 'var(--fujin-status-warning)', fontWeight: 600 }}>
        Save these codes now. They will not be shown again.
      </p>
      <p style={{ ...TEXT, marginTop: 4 }}>
        Each code works once. Use one to sign in when you cannot use your authenticator app,
        for example after losing your phone.
      </p>
      <ul
        style={{
          listStyle:           'none',
          padding:             0,
          margin:              '12px 0 0',
          display:             'grid',
          gridTemplateColumns: 'repeat(auto-fill, minmax(130px, 1fr))',
          gap:                 '6px 16px',
          fontFamily:          'monospace',
          fontSize:            14,
          color:               'var(--fujin-text-primary)',
          userSelect:          'all',
        }}
      >
        {codes.map((code) => <li key={code}>{code}</li>)}
      </ul>
      <div style={{ ...BUTTON_ROW, justifyContent: 'flex-start' }}>
        <button type="button" style={BUTTON_SECONDARY} onClick={() => { void copy(); }}>Copy codes</button>
        <button type="button" style={BUTTON_SECONDARY} onClick={download}>Download as text file</button>
        <button type="button" style={BUTTON_PRIMARY} onClick={onDone}>I have saved them</button>
      </div>
      <p role="status" style={{ ...TEXT, marginTop: 8, minHeight: 18 }}>{copyState}</p>
    </div>
  );
}
