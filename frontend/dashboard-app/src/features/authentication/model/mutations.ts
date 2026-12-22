import { useMutation } from '@tanstack/react-query';
import { authenticationApi } from '@/entities/authentication';
import type { LoginInput, RegisterInput } from '@/entities/authentication';

export function useRegisterMutation() {
  return useMutation({
    mutationFn: (input: RegisterInput) => authenticationApi.register(input),
  });
}

export function useLoginMutation() {
  return useMutation({
    mutationFn: (input: LoginInput) => authenticationApi.login(input),
  });
}
