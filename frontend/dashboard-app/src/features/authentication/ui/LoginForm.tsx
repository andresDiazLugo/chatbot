import { zodResolver } from '@hookform/resolvers/zod';
import { FiLock, FiMail } from 'react-icons/fi';
import { useForm } from 'react-hook-form';
import { Link } from 'react-router-dom';
import { Button } from '@shared/ui/button';
import { Input } from '@shared/ui/input';
import { AuthenticationFormShell } from '@/entities/authentication/ui';
import { loginSchema, type LoginFormValues } from '../model/schemas';
import { useLoginMutation } from '../model/mutations';

export function LoginForm() {
  const mutation = useLoginMutation();
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<LoginFormValues>({ resolver: zodResolver(loginSchema) });

  return (
    <AuthenticationFormShell
      title="Bienvenido de nuevo."
      description="Accede a tu espacio de trabajo y sigue avanzando."
      footer={
        <>
          {' '}
          &iquest;A&uacute;n no tienes una cuenta?{' '}
          <Link className="font-semibold text-accent-cyan hover:text-neutral-white" to="/register">
            Reg&iacute;strate
          </Link>
        </>
      }
    >
      <form
        className="flex flex-col gap-5"
        onSubmit={handleSubmit((values) => mutation.mutate(values))}
        noValidate
      >
        <Input
          icon={FiMail}
          label="Correo electr&oacute;nico"
          type="email"
          autoComplete="email"
          placeholder="ana@empresa.com"
          required
          error={errors.email?.message}
          {...register('email')}
        />
        <Input
          icon={FiLock}
          label="Contrase&ntilde;a"
          type="password"
          autoComplete="current-password"
          placeholder="Tu contrase&ntilde;a"
          required
          error={errors.password?.message}
          {...register('password')}
        />
        <div className="flex justify-end">
          <a
            className="text-caption text-accent-cyan hover:text-neutral-white"
            href="#forgot-password"
          >
            &iquest;Olvidaste tu contrase&ntilde;a?
          </a>
        </div>
        <Button type="submit" size="lg" loading={mutation.isPending} className="mt-2 w-full">
          Iniciar sesi&oacute;n
        </Button>
        {mutation.isError && (
          <p role="alert" aria-live="polite" className="text-center text-caption text-red-300">
            No pudimos iniciar sesi&oacute;n. Intenta nuevamente.
          </p>
        )}
      </form>
    </AuthenticationFormShell>
  );
}
