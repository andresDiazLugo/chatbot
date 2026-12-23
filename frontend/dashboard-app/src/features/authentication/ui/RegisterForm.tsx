import { zodResolver } from '@hookform/resolvers/zod';
import { FiAtSign, FiLock, FiUser } from 'react-icons/fi';
import { useForm } from 'react-hook-form';
import { Link } from 'react-router-dom';
import { Button } from '@shared/ui/button';
import { Input } from '@shared/ui/input';
import { AuthenticationFormShell } from '@/entities/authentication/ui';
import { registerSchema, type RegisterFormValues } from '../model/schemas';
import { useRegisterMutation } from '../model/mutations';

export function RegisterForm() {
  const mutation = useRegisterMutation();
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<RegisterFormValues>({ resolver: zodResolver(registerSchema) });

  return (
    <AuthenticationFormShell
      title="Crea tu cuenta."
      description="Empieza a construir una operaci&oacute;n m&aacute;s simple para tu negocio."
      footer={
        <>
          {' '}
          &iquest;Ya tienes una cuenta?{' '}
          <Link className="font-semibold text-accent-cyan hover:text-neutral-white" to="/login">
            Inicia sesi&oacute;n
          </Link>
        </>
      }
    >
      <form
        className="flex flex-col gap-5"
        onSubmit={handleSubmit((values) => mutation.mutate(values))}
        noValidate
      >
        <div className="grid gap-5 sm:grid-cols-2">
          <Input
            icon={FiUser}
            label="Nombre"
            autoComplete="given-name"
            placeholder="Ana"
            required
            error={errors.firstName?.message}
            {...register('firstName')}
          />
          <Input
            icon={FiUser}
            label="Apellido"
            autoComplete="family-name"
            placeholder="Garc&iacute;a"
            required
            error={errors.lastName?.message}
            {...register('lastName')}
          />
        </div>
        <Input
          icon={FiAtSign}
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
          autoComplete="new-password"
          placeholder="M&iacute;nimo 8 caracteres"
          required
          error={errors.password?.message}
          {...register('password')}
        />
        <Button type="submit" size="lg" loading={mutation.isPending} className="mt-2 w-full">
          Crear cuenta
        </Button>
        {mutation.isError && (
          <p role="alert" aria-live="polite" className="text-center text-caption text-red-300">
            No pudimos crear la cuenta. Intenta nuevamente.
          </p>
        )}
      </form>
    </AuthenticationFormShell>
  );
}
