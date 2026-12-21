import React, { Suspense, lazy } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { Layout } from './components/layout/Layout';

const Login = lazy(() => import('./pages/Login').then((module) => ({ default: module.Login })));
const ForgotPassword = lazy(() =>
  import('./pages/ForgotPassword').then((module) => ({ default: module.ForgotPassword })),
);
const ResetPassword = lazy(() =>
  import('./pages/ResetPassword').then((module) => ({ default: module.ResetPassword })),
);
const VerifyEmail = lazy(() => import('./pages/VerifyEmail').then((module) => ({ default: module.VerifyEmail })));
const Privacy = lazy(() => import('./pages/Legal').then((module) => ({ default: module.Privacy })));
const Terms = lazy(() => import('./pages/Legal').then((module) => ({ default: module.Terms })));
const Settings = lazy(() => import('./pages/Settings').then((module) => ({ default: module.Settings })));
const Connect = lazy(() => import('./pages/Connect').then((module) => ({ default: module.Connect })));
const Dashboard = lazy(() => import('./pages/Dashboard').then((module) => ({ default: module.Dashboard })));
const Products = lazy(() => import('./pages/Products').then((module) => ({ default: module.Products })));
const Leaks = lazy(() => import('./pages/Leaks').then((module) => ({ default: module.Leaks })));
const Recommendations = lazy(() =>
  import('./pages/Recommendations').then((module) => ({ default: module.Recommendations })),
);
const Experiments = lazy(() =>
  import('./pages/Experiments').then((module) => ({ default: module.Experiments })),
);
const Integrations = lazy(() =>
  import('./pages/Integrations').then((module) => ({ default: module.Integrations })),
);

const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated } = useAuth();
  const location = useLocation();
  if (!isAuthenticated) {
    // Remember where they were going (e.g. a Shopify install link) so sign-in can return there.
    const wanted = location.pathname + location.search;
    return <Navigate to={wanted === '/' ? '/login' : `/login?next=${encodeURIComponent(wanted)}`} replace />;
  }
  return <>{children}</>;
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Suspense fallback={<div className="p-8 text-sm text-slate-500">Loading page…</div>}>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/forgot-password" element={<ForgotPassword />} />
            <Route path="/reset-password" element={<ResetPassword />} />
            <Route path="/verify-email" element={<VerifyEmail />} />
            <Route path="/privacy" element={<Privacy />} />
            <Route path="/terms" element={<Terms />} />
            <Route
              path="/"
              element={
                <ProtectedRoute>
                  <Layout />
                </ProtectedRoute>
              }
            >
              <Route index element={<Dashboard />} />
              <Route path="products" element={<Products />} />
              <Route path="leaks" element={<Leaks />} />
              <Route path="recommendations" element={<Recommendations />} />
              <Route path="experiments" element={<Experiments />} />
              <Route path="integrations" element={<Integrations />} />
              <Route path="settings" element={<Settings />} />
              <Route path="connect" element={<Connect />} />
            </Route>
          </Routes>
        </Suspense>
      </BrowserRouter>
    </AuthProvider>
  );
};

export default App;
