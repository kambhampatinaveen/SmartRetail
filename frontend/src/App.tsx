import { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Toaster } from "sonner";

import { ManagerLayout } from "@/components/manager/ManagerLayout";
import { EmployeeLayout } from "@/components/pos/EmployeeLayout";
import { ProtectedRoute } from "@/components/ProtectedRoute";
import { ShopLayout } from "@/components/shop/ShopLayout";
import { AuthProvider } from "@/context/AuthContext";
import { CartProvider } from "@/context/CartContext";
import { LandingPage } from "@/pages/LandingPage";
import { LoginPage } from "@/pages/LoginPage";

// Lazy-load portal pages so initial load stays fast and small
const ChangePasswordPage = lazy(() =>
  import("@/pages/ChangePasswordPage").then((m) => ({ default: m.ChangePasswordPage }))
);
const RegisterCustomerPage = lazy(() =>
  import("@/pages/RegisterCustomerPage").then((m) => ({ default: m.RegisterCustomerPage }))
);
const GoogleAuthCompletePage = lazy(() =>
  import("@/pages/GoogleAuthCompletePage").then((m) => ({ default: m.GoogleAuthCompletePage }))
);
const UnauthorizedPage = lazy(() =>
  import("@/pages/UnauthorizedPage").then((m) => ({ default: m.UnauthorizedPage }))
);

// Customer storefront
const ShopHomePage = lazy(() =>
  import("@/pages/shop/ShopHomePage").then((m) => ({ default: m.ShopHomePage }))
);
const ProductListingPage = lazy(() =>
  import("@/pages/shop/ProductListingPage").then((m) => ({ default: m.ProductListingPage }))
);
const ProductDetailPage = lazy(() =>
  import("@/pages/shop/ProductDetailPage").then((m) => ({ default: m.ProductDetailPage }))
);
const CartPage = lazy(() =>
  import("@/pages/shop/CartPage").then((m) => ({ default: m.CartPage }))
);
const CheckoutPage = lazy(() =>
  import("@/pages/shop/CheckoutPage").then((m) => ({ default: m.CheckoutPage }))
);
const OrdersHistoryPage = lazy(() =>
  import("@/pages/shop/OrdersHistoryPage").then((m) => ({ default: m.OrdersHistoryPage }))
);
const OrderDetailPage = lazy(() =>
  import("@/pages/shop/OrderDetailPage").then((m) => ({ default: m.OrderDetailPage }))
);
const OrderSuccessPage = lazy(() =>
  import("@/pages/shop/OrderSuccessPage").then((m) => ({ default: m.OrderSuccessPage }))
);
const CustomerInsightsPage = lazy(() =>
  import("@/pages/shop/CustomerInsightsPage").then((m) => ({ default: m.CustomerInsightsPage }))
);
const AccountPage = lazy(() =>
  import("@/pages/shop/AccountPage").then((m) => ({ default: m.AccountPage }))
);

// Manager portal
const ManagerDashboardPage = lazy(() =>
  import("@/pages/manager/ManagerDashboardPage").then((m) => ({ default: m.ManagerDashboardPage }))
);
const ProductsPage = lazy(() =>
  import("@/pages/manager/ProductsPage").then((m) => ({ default: m.ProductsPage }))
);
const InventoryPage = lazy(() =>
  import("@/pages/manager/InventoryPage").then((m) => ({ default: m.InventoryPage }))
);
const CategoriesPage = lazy(() =>
  import("@/pages/manager/CategoriesPage").then((m) => ({ default: m.CategoriesPage }))
);
const EmployeesPage = lazy(() =>
  import("@/pages/manager/EmployeesPage").then((m) => ({ default: m.EmployeesPage }))
);
const SuppliersPage = lazy(() =>
  import("@/pages/manager/SuppliersPage").then((m) => ({ default: m.SuppliersPage }))
);
const ManagerSalesHistoryPage = lazy(() =>
  import("@/pages/manager/SalesHistoryPage").then((m) => ({ default: m.SalesHistoryPage }))
);
const FestivalCalendarPage = lazy(() =>
  import("@/pages/manager/FestivalCalendarPage").then((m) => ({ default: m.FestivalCalendarPage }))
);
const NotificationsPage = lazy(() =>
  import("@/pages/manager/NotificationsPage").then((m) => ({ default: m.NotificationsPage }))
);
const SettingsPage = lazy(() =>
  import("@/pages/manager/SettingsPage").then((m) => ({ default: m.SettingsPage }))
);

// Employee portal
const EmployeeDashboardPage = lazy(() =>
  import("@/pages/employee/EmployeeDashboardPage").then((m) => ({ default: m.EmployeeDashboardPage }))
);
const POSBillingPage = lazy(() =>
  import("@/pages/employee/POSBillingPage").then((m) => ({ default: m.POSBillingPage }))
);
const EmployeeProductsPage = lazy(() =>
  import("@/pages/employee/EmployeeProductsPage").then((m) => ({ default: m.EmployeeProductsPage }))
);
const EmployeeInventoryPage = lazy(() =>
  import("@/pages/employee/EmployeeInventoryPage").then((m) => ({ default: m.EmployeeInventoryPage }))
);
const DailyHistoryPage = lazy(() =>
  import("@/pages/employee/DailyHistoryPage").then((m) => ({ default: m.DailyHistoryPage }))
);
const ReturnsPage = lazy(() =>
  import("@/pages/employee/ReturnsPage").then((m) => ({ default: m.ReturnsPage }))
);
const OnlineOrdersPage = lazy(() =>
  import("@/pages/staff/OnlineOrdersPage").then((m) => ({ default: m.OnlineOrdersPage }))
);

function RouteFallback() {
  return (
    <div className="flex min-h-[40vh] items-center justify-center">
      <div className="kv-mono text-[11px] text-[var(--kv-muted-2)] animate-pulse">
        Loading...
      </div>
    </div>
  );
}

function App() {
  return (
    <AuthProvider>
      <CartProvider>
        <BrowserRouter>
          <Suspense fallback={<RouteFallback />}>
            <Routes>
              {/* Public landing & auth */}
              <Route path="/" element={<LandingPage />} />
              <Route path="/login" element={<LoginPage />} />
              <Route path="/register" element={<Navigate to="/register/customer" replace />} />
              <Route path="/register/customer" element={<RegisterCustomerPage />} />
              <Route path="/auth/google/complete" element={<GoogleAuthCompletePage />} />
              <Route
                path="/change-password"
                element={
                  <ProtectedRoute
                    allowedRoles={["customer", "employee", "manager"]}
                    allowPasswordChangePending
                  >
                    <ChangePasswordPage />
                  </ProtectedRoute>
                }
              />
              <Route path="/unauthorized" element={<UnauthorizedPage />} />

              {/* Redirect legacy multi-shop URLs to the single store */}
              <Route path="/shops" element={<Navigate to="/shop" replace />} />
              <Route path="/shops/*" element={<Navigate to="/shop" replace />} />

              {/* Single-store Customer Storefront (/shop) */}
              <Route
                path="/shop"
                element={
                  <ProtectedRoute allowedRoles={["customer"]} redirectTo="/register/customer">
                    <ShopLayout />
                  </ProtectedRoute>
                }
              >
                <Route index element={<ShopHomePage />} />
                <Route path="products" element={<ProductListingPage />} />
                <Route path="products/:id" element={<ProductDetailPage />} />
                <Route path="cart" element={<CartPage />} />
                <Route path="checkout" element={<CheckoutPage />} />
                <Route path="orders" element={<OrdersHistoryPage />} />
                <Route path="orders/:id" element={<OrderDetailPage />} />
                <Route path="orders/:id/success" element={<OrderSuccessPage />} />
                <Route path="insights" element={<CustomerInsightsPage />} />
                <Route path="account" element={<AccountPage />} />
                <Route path="*" element={<Navigate to="/shop" replace />} />
              </Route>

              {/* Manager Portal */}
              <Route
                path="/manager"
                element={
                  <ProtectedRoute allowedRoles={["manager"]}>
                    <ManagerLayout />
                  </ProtectedRoute>
                }
              >
                <Route index element={<ManagerDashboardPage />} />
                <Route path="orders" element={<OnlineOrdersPage />} />
                <Route path="products" element={<ProductsPage />} />
                <Route path="inventory" element={<InventoryPage />} />
                <Route path="categories" element={<CategoriesPage />} />
                <Route path="employees" element={<EmployeesPage />} />
                <Route path="suppliers" element={<SuppliersPage />} />
                <Route path="sales-history" element={<ManagerSalesHistoryPage />} />
                <Route path="festivals" element={<FestivalCalendarPage />} />
                <Route path="notifications" element={<NotificationsPage />} />
                <Route path="stock-history" element={<Navigate to="/manager/sales-history" replace />} />
                <Route path="settings" element={<SettingsPage />} />
                <Route path="*" element={<Navigate to="/manager" replace />} />
              </Route>

              {/* Employee Portal */}
              <Route
                path="/employee"
                element={
                  <ProtectedRoute allowedRoles={["employee", "manager"]}>
                    <EmployeeLayout />
                  </ProtectedRoute>
                }
              >
                <Route index element={<EmployeeDashboardPage />} />
                <Route path="billing" element={<POSBillingPage />} />
                <Route path="products" element={<EmployeeProductsPage />} />
                <Route path="inventory" element={<EmployeeInventoryPage />} />
                <Route path="orders" element={<OnlineOrdersPage />} />
                <Route path="daily-history" element={<DailyHistoryPage />} />
                <Route path="history" element={<Navigate to="/employee/daily-history" replace />} />
                <Route path="returns" element={<ReturnsPage />} />
                <Route path="*" element={<Navigate to="/employee" replace />} />
              </Route>

              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Suspense>
          <Toaster position="top-right" richColors />
        </BrowserRouter>
      </CartProvider>
    </AuthProvider>
  );
}

export default App;
