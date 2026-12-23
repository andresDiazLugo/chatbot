import { createBrowserRouter, Navigate } from 'react-router-dom';
import { ProductsPage } from '@/pages/products';
import { NotFoundPage } from '@/pages/not-found';
import { ComponentsPage } from '@/pages/components';
import { routes } from '@shared/config/routes';
import { LoginPage, RegisterPage } from '@/pages/authentication';
import { OrganizationLayout } from '@/widgets/organization-layout';
import { SummaryPage } from '@/pages/summary';

export const router = createBrowserRouter([
  {
    element: <OrganizationLayout />,
    children: [
      { path: routes.dashboard, element: <Navigate to={routes.summary} replace /> },
      { path: routes.summary, element: <SummaryPage /> },
      { path: routes.products, element: <ProductsPage /> },
      { path: routes.components, element: <ComponentsPage /> },
    ],
  },
  { path: routes.login, element: <LoginPage /> },
  { path: routes.register, element: <RegisterPage /> },
  { path: '*', element: <NotFoundPage /> },
]);
