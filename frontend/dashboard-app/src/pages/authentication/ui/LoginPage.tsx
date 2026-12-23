import { LoginForm } from '@/features/authentication';
import { AuthenticationPageLayout } from './AuthenticationPageLayout';

export function LoginPage() {
  return (
    <AuthenticationPageLayout>
      <LoginForm />
    </AuthenticationPageLayout>
  );
}
