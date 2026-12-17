// Styles shared by the Settings page's sign-in security parts, matching the
// inline styles the other pages use.

export const LABEL: React.CSSProperties = {
  display:      'block',
  fontFamily:   'inherit',
  fontSize:     12,
  fontWeight:   600,
  color:        'var(--fujin-text-secondary)',
  marginBottom: 4,
};

export const INPUT: React.CSSProperties = {
  display:    'block',
  width:      '100%',
  fontFamily: 'inherit',
  fontSize:   13,
  color:      'var(--fujin-text-primary)',
  background: 'var(--fujin-bg-elevated)',
  border:     '1px solid var(--fujin-border-subtle)',
  padding:    '6px 10px',
  outline:    'none',
  boxSizing:  'border-box',
};

export const CODE_INPUT: React.CSSProperties = {
  ...INPUT,
  fontFamily:    'monospace',
  letterSpacing: 1,
};

export const HELPER: React.CSSProperties = {
  display:   'block',
  marginTop: 4,
  fontSize:  11,
  color:     'var(--fujin-text-muted)',
};

export const TEXT: React.CSSProperties = {
  margin:     0,
  fontSize:   12,
  lineHeight: 1.5,
  color:      'var(--fujin-text-secondary)',
};

export const ERROR_TEXT: React.CSSProperties = {
  margin:   0,
  fontSize: 12,
  color:    'var(--fujin-status-danger)',
};

export const SECTION_TITLE: React.CSSProperties = {
  fontSize:      13,
  fontWeight:    600,
  color:         'var(--fujin-text-secondary)',
  margin:        '0 0 12px',
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
};

export const SECTION: React.CSSProperties = {
  marginTop:  32,
  paddingTop: 24,
  borderTop:  '1px solid var(--fujin-border-subtle)',
};

export const PANEL: React.CSSProperties = {
  background: 'var(--fujin-bg-surface)',
  border:     '1px solid var(--fujin-border-subtle)',
  padding:    16,
};

const BUTTON_BASE: React.CSSProperties = {
  fontFamily: 'inherit',
  fontSize:   12,
  padding:    '6px 14px',
  cursor:     'pointer',
  whiteSpace: 'nowrap',
};

export const BUTTON_PRIMARY: React.CSSProperties = {
  ...BUTTON_BASE,
  fontWeight: 600,
  border:     '1px solid var(--fujin-interactive-default)',
  background: 'var(--fujin-interactive-default)',
  color:      'var(--fujin-text-primary)',
};

export const BUTTON_SECONDARY: React.CSSProperties = {
  ...BUTTON_BASE,
  border:     '1px solid var(--fujin-border-subtle)',
  background: 'transparent',
  color:      'var(--fujin-text-secondary)',
};

export const BUTTON_DANGER: React.CSSProperties = {
  ...BUTTON_BASE,
  border:     '1px solid var(--fujin-status-danger)',
  background: 'transparent',
  color:      'var(--fujin-status-danger)',
};

export function disabledStyle(style: React.CSSProperties, disabled: boolean): React.CSSProperties {
  return disabled ? { ...style, opacity: 0.6, cursor: 'not-allowed' } : style;
}

export const BUTTON_ROW: React.CSSProperties = {
  display:        'flex',
  flexWrap:       'wrap',
  gap:            8,
  justifyContent: 'flex-end',
  marginTop:      16,
};
