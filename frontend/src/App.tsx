import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Toaster } from "sonner";

import { ManagerLayout } from "@/components/manager/ManagerLayout";
import { EmployeeLayout } from "@/components/pos/EmployeeLayout";
import { ProtectedRoute } from "@/components/ProtectedRoute";
import { ShopLayout } from "@/components/shop/ShopLayout";
import { AuthProvider } from "@/context/AuthContext";
import { CartProvider } from "@/context/CartContext";
import { ChangePasswordPage } from "@/pages/ChangePasswordPage";
import { DailyHistoryPage } from "@/pages/employee/DailyHistoryPage";
import { EmployeeDashboardPage } from "@/pages/employee/EmployeeDashboardPage";
import { EmployeeInventoryPage } from "@/pages/employee/EmployeeInventoryPage";
import { EmployeeProductsPage } from "@/pages/employee/EmployeeProductsPage";
import { POSBillingPage } from "@/pages/employee/POSBillingPage";
import { ReturnsPage } from "@/pages/employee/ReturnsPage";
import { LandingPage } from "@/pages/LandingPage";
import { LoginPage } from "@/pages/LoginPage";
import { CategoriesPage } from "@/pages/manager/CategoriesPage";
import { AIInsightsPage } from "@/pages/manager/AIInsightsPage";
import { EmployeesPage } from "@/pages/manager/EmployeesPage";
import { InventoryPage } from "@/pages/manager/InventoryPage";
import { ManagerDashboardPage } from "@/pages/manager/ManagerDashboardPage";
import { NotificationsPage } from "@/pages/manager/NotificationsPage";
import { ProductsPage } from "@/pages/manager/ProductsPage";
import { SalesHistoryPage as ManagerSalesHistoryPage } from "@/pages/manager/SalesHistoryPage";
import { SettingsPage } from "@/pages/manager/SettingsPage";
import { SuppliersPage } from "@/pages/manager/SuppliersPage";
import { RegisterCustomerPage } from "@/pages/RegisterCustomerPage";
import { GoogleAuthCompletePage } from "@/pages/GoogleAuthCompletePage";
import { AccountPage } from "@/pages/shop/AccountPage";
import { CustomerInsightsPage } from "@/pages/shop/CustomerInsightsPage";
import { CartPage } from "@/pages/shop/CartPage";
import { CheckoutPage } from "@/pages/shop/CheckoutPage";
import { OrderDetailPage } from "@/pages/shop/OrderDetailPage";
import { OrdersHistoryPage } from "@/pages/shop/OrdersHistoryPage";
import { OrderSuccessPage } from "@/pages/shop/OrderSuccessPage";
import { ProductDetailPage } from "@/pages/shop/ProductDetailPage";
import { ProductListingPage } from "@/pages/shop/ProductListingPage";
import { ShopHomePage } from "@/pages/shop/ShopHomePage";
import { OnlineOrdersPage } from "@/pages/staff/OnlineOrdersPage";
import { UnauthorizedPage } from "@/pages/UnauthorizedPage";

function App() {
  return (
    <AuthProvider>
      <CartProvider>
        <BrowserRouter>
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
              <Route path="ai-insights" element={<AIInsightsPage />} />
              <Route path="ai-intelligence" element={<AIInsightsPage />} />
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
          <Toaster position="top-right" richColors />
        </BrowserRouter>
      </CartProvider>
    </AuthProvider>
  );
}

export default App;
