import { FiCalendar, FiMessageCircle, FiPackage, FiUsers } from 'react-icons/fi';

export const summaryMetrics = [
  { label: 'Conversaciones este mes', value: '128', change: '+12%', icon: FiMessageCircle },
  { label: 'Contactos nuevos', value: '42', change: '+8%', icon: FiUsers },
  { label: 'Productos activos', value: '16', change: '+4%', icon: FiPackage },
  { label: 'Citas agendadas', value: '24', change: '+16%', icon: FiCalendar },
] as const;

export const recentActivity = [
  ['Nueva conversación iniciada', 'Cliente web · Hace 8 minutos', FiMessageCircle],
  ['Producto actualizado', 'Plan Pro · Hace 42 minutos', FiPackage],
  ['Cita agendada', 'Reunión de diagnóstico · Hoy, 15:30', FiCalendar],
  ['Nuevo miembro agregado', 'María González · Ayer', FiUsers],
] as const;
