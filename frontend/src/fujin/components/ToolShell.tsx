import { AppShell, Stack, Tooltip, UnstyledButton } from '@mantine/core';
import { useDisclosure } from '@mantine/hooks';
import { useState, useCallback, type ReactNode } from 'react';
import tokens from '../tokens.json';

const RAIL_EXPANDED    = 220;
const RAIL_COLLAPSED   = 68;
const NAV_ITEM_HEIGHT  = 40;
const NAV_ID           = 'fujin-main-nav';

export interface NavItem {
  icon:     ReactNode;
  label:    string;
  active?:  boolean;
  onClick?: () => void;
}

export interface ToolShellProps {
  navItems:  NavItem[];
  logo?:     ReactNode;
  footer?:   ReactNode;
  children:  ReactNode;
  header?:   (controls: { toggleMobile: () => void; mobileOpen: boolean }) => ReactNode;
  /** Show the header bar only on small screens (where the navbar is collapsed). */
  headerMobileOnly?: boolean;
}

export function ToolShell({ navItems, logo, footer, children, header, headerMobileOnly }: ToolShellProps) {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('fujin-rail-collapsed') === 'true');
  const toggleRail = useCallback(() => setCollapsed(c => {
    const next = !c;
    localStorage.setItem('fujin-rail-collapsed', String(next));
    return next;
  }), []);
  const [mobileOpen,  { toggle: toggleMobile, close: closeMobile }] = useDisclosure(false);
  const [hoveredLabel, setHoveredLabel] = useState<string | null>(null);

  const railWidth = collapsed ? RAIL_COLLAPSED : RAIL_EXPANDED;

  const rail: React.CSSProperties = {
    background:   'var(--fujin-bg-surface)',
    borderRight:  `1px solid var(--fujin-border-subtle)`,
    display:      'flex',
    flexDirection:'column',
    transition:   `width ${tokens.transition.duration.base} ${tokens.transition.easing.default}`,
    overflowX:    'hidden',
  };

  const logoBar: React.CSSProperties = {
    padding:         tokens.spacing.scale.md,
    borderBottom:    `1px solid var(--fujin-border-subtle)`,
    display:         'flex',
    alignItems:      'center',
    justifyContent:  collapsed ? 'center' : 'flex-start',
    gap:             tokens.spacing.scale.sm,
    color:           'var(--fujin-text-primary)',
    cursor:          'pointer',
    userSelect:      'none',
    flexShrink:      0,
  };

  const logoLabel: React.CSSProperties = {
    fontFamily:  tokens.typography.fontFamily.base,
    fontSize:    tokens.typography.fontSize.sm,
    fontWeight:  tokens.typography.fontWeight.semibold,
    whiteSpace:  'nowrap',
    overflow:    'hidden',
  };

  const footerSlot: React.CSSProperties = {
    borderTop:      `1px solid var(--fujin-border-subtle)`,
    padding:        tokens.spacing.scale.sm,
    flexShrink:     0,
    display:        'flex',
    justifyContent: collapsed ? 'center' : 'stretch',
  };

  const main: React.CSSProperties = {
    background: 'var(--fujin-bg-base)',
    minHeight:  '100vh',
  };

  const headerBar: React.CSSProperties = {
    background:    'var(--fujin-bg-surface)',
    borderBottom:  `1px solid var(--fujin-border-subtle)`,
    display:       'flex',
    alignItems:    'center',
    padding:       `0 ${tokens.spacing.scale.md}px`,
  };

  return (
    <AppShell
      header={header
        ? { height: headerMobileOnly
              ? { base: tokens.spacing.scale.xl * 2, sm: 0 }
              : tokens.spacing.scale.xl * 2 }
        : undefined}
      navbar={{
        width:     railWidth,
        breakpoint:'sm',
        collapsed: { mobile: !mobileOpen },
      }}
      padding={0}
    >
      {header && (
        <AppShell.Header style={headerBar} hiddenFrom={headerMobileOnly ? 'sm' : undefined}>
          {header({ toggleMobile, mobileOpen })}
        </AppShell.Header>
      )}
      <AppShell.Navbar style={rail}>

        {/* Logo / collapse toggle. Its name says what it does, since the
            collapsed rail shows only the logo. */}
        <UnstyledButton
          onClick={toggleRail}
          style={logoBar}
          aria-label={collapsed ? 'Expand menu' : 'Collapse menu'}
          aria-expanded={!collapsed}
          aria-controls={NAV_ID}
        >
          {logo}
          {!collapsed && <span style={logoLabel} aria-hidden="true">Menu</span>}
        </UnstyledButton>

        {/* Nav items. A collapsed rail shows icons only, so each button
            carries its label as its accessible name; the tooltip alone is
            not announced. */}
        <nav
          id={NAV_ID}
          aria-label="Main"
          style={{ flex: 1, overflowY: 'auto', padding: `${tokens.spacing.scale.xs}px 0` }}
        >
          <Stack gap={0}>
            {navItems.map((item) =>
              collapsed ? (
                <Tooltip key={item.label} label={item.label} position="right" withArrow={false} radius={tokens.radius.default}>
                  <UnstyledButton
                    onClick={() => { item.onClick?.(); closeMobile(); }}
                    aria-label={item.label}
                    aria-current={item.active ? 'page' : undefined}
                    style={{
                      display:         'flex',
                      alignItems:      'center',
                      justifyContent:  'center',
                      height:          NAV_ITEM_HEIGHT,
                      width:           '100%',
                      color:           item.active
                                         ? 'var(--fujin-text-primary)'
                                         : 'var(--fujin-text-muted)',
                      background:      item.active
                                         ? 'var(--fujin-bg-elevated)'
                                         : 'transparent',
                    }}
                  >
                    {item.icon}
                  </UnstyledButton>
                </Tooltip>
              ) : (
                <UnstyledButton
                  key={item.label}
                  onClick={() => { item.onClick?.(); closeMobile(); }}
                  onMouseEnter={() => setHoveredLabel(item.label)}
                  onMouseLeave={() => setHoveredLabel(null)}
                  aria-current={item.active ? 'page' : undefined}
                  style={{
                    display:      'flex',
                    alignItems:   'center',
                    gap:          tokens.spacing.scale.sm,
                    height:       NAV_ITEM_HEIGHT,
                    width:        '100%',
                    padding:      `0 ${tokens.spacing.scale.sm}px`,
                    borderRadius: tokens.radius.default,
                    background:   item.active || hoveredLabel === item.label
                                    ? 'var(--fujin-bg-elevated)'
                                    : 'transparent',
                    color:        item.active
                                    ? 'var(--fujin-text-primary)'
                                    : 'var(--fujin-text-secondary)',
                    fontFamily:   tokens.typography.fontFamily.base,
                    fontSize:     tokens.typography.fontSize.sm,
                    cursor:       'pointer',
                    whiteSpace:   'nowrap',
                    overflow:     'hidden',
                    transition:   `background ${tokens.transition.duration.base} ${tokens.transition.easing.default}`,
                  }}
                >
                  <span aria-hidden="true" style={{ display: 'flex' }}>{item.icon}</span>
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{item.label}</span>
                </UnstyledButton>
              )
            )}
          </Stack>
        </nav>

        {/* Footer slot — user profile, settings, etc. */}
        {footer && <div style={footerSlot}>{footer}</div>}

      </AppShell.Navbar>

      <AppShell.Main style={main}>
        {children}
      </AppShell.Main>
    </AppShell>
  );
}
