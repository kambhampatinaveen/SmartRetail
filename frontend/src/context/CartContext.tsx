import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { toast } from "sonner";

import { useAuth } from "@/context/AuthContext";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import {
  addCartItem,
  clearCartApi,
  fetchCart,
  removeCartItem,
  updateCartItem,
} from "@/lib/shopApi";
import type { Cart } from "@/types/shop";

interface CartContextValue {
  cart: Cart | null;
  itemCount: number;
  loading: boolean;
  drawerOpen: boolean;
  openDrawer: () => void;
  closeDrawer: () => void;
  refreshCart: () => Promise<void>;
  addItem: (productId: number, quantity?: number) => Promise<boolean>;
  updateQuantity: (itemId: number, quantity: number) => Promise<void>;
  removeItem: (itemId: number) => Promise<void>;
  clearCart: () => Promise<void>;
}

const CartContext = createContext<CartContextValue | undefined>(undefined);

export function CartProvider({ children }: { children: ReactNode }) {
  const { user, isAuthenticated } = useAuth();
  const isCustomer = isAuthenticated && user?.role === "customer";

  const [cart, setCart] = useState<Cart | null>(null);
  const [loading, setLoading] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const refreshCart = useCallback(async () => {
    if (!isCustomer) {
      setCart(null);
      return;
    }
    setLoading(true);
    try {
      setCart(await fetchCart());
    } catch {
      // Ignore transient errors during hydration
    } finally {
      setLoading(false);
    }
  }, [isCustomer]);

  useEffect(() => {
    void refreshCart();
  }, [refreshCart]);

  useLiveEventListener(
    useCallback(() => {
      void refreshCart();
    }, [refreshCart])
  );

  const addItem = useCallback(
    async (productId: number, quantity = 1): Promise<boolean> => {
      if (!isCustomer) {
        toast.error("Please sign in with a customer account to add items to your cart.");
        return false;
      }
      try {
        const updated = await addCartItem(productId, quantity);
        setCart(updated);
        toast.success("Added to cart.");
        return true;
      } catch (err) {
        toast.error(extractApiError(err, "Could not add item to cart."));
        return false;
      }
    },
    [isCustomer]
  );

  const updateQuantity = useCallback(async (itemId: number, quantity: number) => {
    if (quantity <= 0) {
      try {
        setCart(await removeCartItem(itemId));
      } catch (err) {
        toast.error(extractApiError(err, "Could not remove item."));
      }
      return;
    }
    try {
      setCart(await updateCartItem(itemId, quantity));
    } catch (err) {
      toast.error(extractApiError(err, "Could not update quantity."));
    }
  }, []);

  const removeItem = useCallback(async (itemId: number) => {
    try {
      setCart(await removeCartItem(itemId));
      toast.success("Removed from cart.");
    } catch (err) {
      toast.error(extractApiError(err, "Could not remove item."));
    }
  }, []);

  const clearCart = useCallback(async () => {
    try {
      setCart(await clearCartApi());
      toast.success("Cart cleared.");
    } catch (err) {
      toast.error(extractApiError(err, "Could not clear cart."));
    }
  }, []);

  const value = useMemo<CartContextValue>(
    () => ({
      cart,
      itemCount: cart?.item_count ?? 0,
      loading,
      drawerOpen,
      openDrawer: () => setDrawerOpen(true),
      closeDrawer: () => setDrawerOpen(false),
      refreshCart,
      addItem,
      updateQuantity,
      removeItem,
      clearCart,
    }),
    [cart, loading, drawerOpen, refreshCart, addItem, updateQuantity, removeItem, clearCart]
  );

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export function useCart(): CartContextValue {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error("useCart must be used within CartProvider");
  return ctx;
}
