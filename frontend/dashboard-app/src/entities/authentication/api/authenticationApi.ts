import { apiClient } from '@shared/api/axios';
import type { AuthenticationResponse, LoginInput, RegisterInput } from '../model/types';

// Keep the endpoint in one place so the real backend can replace the mock without changing the forms.
export const authenticationApi = {
  register: async (input: RegisterInput) => {
    const { data } = await apiClient.post<AuthenticationResponse>('/auth/register', input);
    return data;
  },

  login: async (input: LoginInput) => {
    const { data } = await apiClient.post<AuthenticationResponse>('/auth/login', input);
    return data;
  },
};
