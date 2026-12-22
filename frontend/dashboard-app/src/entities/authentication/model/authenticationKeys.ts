export const authenticationKeys = {
  all: ['authentication'] as const,
  session: () => [...authenticationKeys.all, 'session'] as const,
} as const;
