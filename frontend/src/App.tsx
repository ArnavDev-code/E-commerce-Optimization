import React, { Suspense, lazy } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { Layout } from './components/layout/Layout';

const Login = lazy(() => import('./pages/Login').then((module) => ({ default: module.Login })));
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
  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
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
              <Route path="settings" element={<Dashboard />} />
            </Route>
          </Routes>
        </Suspense>
      </BrowserRouter>
    </AuthProvider>
  );
};

export default App;
