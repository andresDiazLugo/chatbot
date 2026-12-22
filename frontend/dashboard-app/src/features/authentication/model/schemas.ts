import { z } from 'zod';

const password = z.string().min(8, 'La contraseña debe tener al menos 8 caracteres.');

export const registerSchema = z.object({
  firstName: z.string().trim().min(2, 'Ingresa tu nombre.'),
  lastName: z.string().trim().min(2, 'Ingresa tu apellido.'),
  email: z.email('Ingresa un correo válido.'),
  password,
});

export const loginSchema = z.object({
  email: z.email('Ingresa un correo válido.'),
  password: z.string().min(1, 'Ingresa tu contraseña.'),
});

export type RegisterFormValues = z.infer<typeof registerSchema>;
export type LoginFormValues = z.infer<typeof loginSchema>;
