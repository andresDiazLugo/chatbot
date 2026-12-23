import { RegisterForm } from '@/features/authentication';
import { AuthenticationPageLayout } from './AuthenticationPageLayout';

export function RegisterPage() {
  return (
    <AuthenticationPageLayout>
      <RegisterForm />
    </AuthenticationPageLayout>
  );
}
