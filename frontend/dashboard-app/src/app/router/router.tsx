import { createBrowserRouter } from 'react-router-dom';
import { ProductsPage } from '@/pages/products';
import { NotFoundPage } from '@/pages/not-found';
import { ComponentsPage } from '@/pages/components';
import { routes } from '@shared/config/routes';
import { LoginPage, RegisterPage } from '@/pages/authentication';
import { OrganizationLayout } from '@/widgets/organization-layout';

export const router = createBrowserRouter([
  {
    element: <OrganizationLayout />,
    children: [
      { path: routes.products, element: <ProductsPage /> },
      { path: routes.components, element: <ComponentsPage /> },
    ],
  },
  { path: routes.login, element: <LoginPage /> },
  { path: routes.register, element: <RegisterPage /> },
  { path: '*', element: <NotFoundPage /> },
]);
