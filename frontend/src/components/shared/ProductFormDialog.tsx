import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  Globe,
  ImagePlus,
  Info,
  Link2,
  Loader2,
  PackageCheck,
  Plus,
  RotateCcw,
  Star,
  Trash2,
  X,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { LinkBarcodeDialog } from "@/components/manager/LinkBarcodeDialog";
import { BarcodeCameraScanner } from "@/components/pos/BarcodeCameraScanner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { extractApiError } from "@/lib/api";
import { inferBarcodeType, normalizeBarcode } from "@/lib/barcode";
import {
  createProduct,
  deleteUploadedProductImage,
  linkProductBarcode,
  lookupBarcodeUnified,
  resolveMediaUrl,
  unlinkProductBarcode,
  updateProduct,
  uploadProductImageWithPath,
} from "@/lib/managerApi";
import type {
  BarcodeEntry,
  CatalogProductItem,
  Category,
  ExternalProductPreview,
  Product,
  UnifiedBarcodeLookupResponse,
} from "@/types/manager";

interface ProductFormState {
  name: string;
  barcode: string;
  no_barcode: boolean;
  brand: string;
  size_label: string;
  sku: string;
  category_id: string;
  description: string;
  price: string;
  purchase_price: string;
  unit: string;
  min_stock: string;
  initial_stock: string;
  image_url: string;
}

const EMPTY_FORM: ProductFormState = {
  name: "",
  barcode: "",
  no_barcode: false,
  brand: "",
  size_label: "",
  sku: "",
  category_id: "",
  description: "",
  price: "",
  purchase_price: "",
  unit: "unit",
  min_stock: "10",
  initial_stock: "0",
  image_url: "",
};

interface ProductFormDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  categories: Category[];
  editing?: Product | null;
  initialBarcode?: string;
  prefillCatalog?: CatalogProductItem | null;
  prefillExternal?: ExternalProductPreview | null;
  initialLookupResult?: UnifiedBarcodeLookupResponse | null;
  role?: "manager" | "employee";
  variant?: "dialog" | "drawer";
  showSaveAndAddToBill?: boolean;
  onSaveAndAddToBill?: (saved: Product) => void | Promise<void>;
  onOpenExistingProduct?: (productId: number) => void;
  onRestockPastProduct?: (productId: number) => void;
  onSaved: (saved?: Product) => void | Promise<void>;
}

export function ProductFormDialog({
  open,
  onOpenChange,
  categories,
  editing = null,
  initialBarcode = "",
  prefillCatalog = null,
  prefillExternal = null,
  initialLookupResult = null,
  role = "manager",
  variant = "dialog",
  showSaveAndAddToBill = false,
  onSaveAndAddToBill,
  onOpenExistingProduct,
  onRestockPastProduct,
  onSaved,
}: ProductFormDialogProps) {
  const navigate = useNavigate();

  const [form, setForm] = useState<ProductFormState>(EMPTY_FORM);
  const [scannedLabel, setScannedLabel] = useState<string | null>(null);
  const [lookupResult, setLookupResult] = useState<UnifiedBarcodeLookupResponse | null>(null);
  const [lookingUp, setLookingUp] = useState(false);
  const [lastLookedUp, setLastLookedUp] = useState<string>("");
  const [linkedCatalogId, setLinkedCatalogId] = useState<number | null>(null);
  const [suggestedPriceMeta, setSuggestedPriceMeta] = useState<string | null>(null);
  const [suggestedPurchaseMeta, setSuggestedPurchaseMeta] = useState<string | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState<string>("");
  const [linkDialogOpen, setLinkDialogOpen] = useState(false);

  // Manager Edit dialog extra barcode management
  const [productBarcodes, setProductBarcodes] = useState<BarcodeEntry[]>([]);
  const [newBarcodeInput, setNewBarcodeInput] = useState("");
  const [updatingBarcodes, setUpdatingBarcodes] = useState(false);

  const [minStockError, setMinStockError] = useState<string | null>(null);
  const [images, setImages] = useState<
    Array<{ image_url: string; image_path: string | null; isNew?: boolean }>
  >([]);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [scannerOpen, setScannerOpen] = useState(false);

  const ALLOWED_TYPES = ["image/jpeg", "image/jpg", "image/png", "image/webp"];
  const MAX_FILE_BYTES = 5 * 1024 * 1024;
  const MAX_IMAGES = 3;

  const makeIdemKey = () =>
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? `act-${crypto.randomUUID()}`
      : `act-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;

  const applyCatalogPrefill = useCallback(
    (entry: CatalogProductItem) => {
      setForm((prev) => ({
        ...prev,
        barcode: entry.barcode,
        no_barcode: false,
        name: entry.name,
        brand: entry.brand ?? "",
        size_label: entry.size_label ?? "",
        unit: entry.size_label || prev.unit || "unit",
        category_id: entry.suggested_category_id
          ? String(entry.suggested_category_id)
          : prev.category_id,
        image_url: entry.image_url ?? "",
        description: entry.description ?? "",
        price: entry.suggested_price ? String(entry.suggested_price) : prev.price,
        purchase_price: entry.suggested_purchase_price
          ? String(entry.suggested_purchase_price)
          : prev.purchase_price,
      }));
      setLinkedCatalogId(entry.id);
      setSuggestedPriceMeta(entry.suggested_price ? String(entry.suggested_price) : null);
      setSuggestedPurchaseMeta(
        entry.suggested_purchase_price ? String(entry.suggested_purchase_price) : null
      );
      setScannedLabel(`${inferBarcodeType(entry.barcode)} ${entry.barcode}`);
    },
    []
  );

  const applyExternalPrefill = useCallback((ext: ExternalProductPreview) => {
    setForm((prev) => ({
      ...prev,
      barcode: ext.barcode,
      no_barcode: false,
      name: ext.name,
      brand: ext.brand ?? "",
      size_label: ext.size_label ?? "",
      unit: ext.size_label || prev.unit || "unit",
      category_id: ext.suggested_category_id
        ? String(ext.suggested_category_id)
        : "",
      image_url: ext.image_url ?? "",
      description: ext.description ?? "",
      price: ext.suggested_price ? String(ext.suggested_price) : prev.price,
    }));
    setLinkedCatalogId(null);
    setSuggestedPriceMeta(ext.suggested_price ? String(ext.suggested_price) : null);
    setScannedLabel(`${inferBarcodeType(ext.barcode)} ${ext.barcode}`);
  }, []);

  const runLookup = useCallback(
    async (rawCode: string, force = false) => {
      if (editing) return;
      const code = normalizeBarcode(rawCode);
      if (!code) return;
      if (!force && code === lastLookedUp) return;

      setLookingUp(true);
      setLastLookedUp(code);
      try {
        const res = await lookupBarcodeUnified(code);
        setLookupResult(res);
        setScannedLabel(`${inferBarcodeType(code)} ${code}`);
        if (res.source === "catalog" && res.catalog_product) {
          applyCatalogPrefill(res.catalog_product);
        } else if (res.source === "external" && res.external_product) {
          applyExternalPrefill(res.external_product);
        } else if (res.source === "not_found") {
          setLinkedCatalogId(null);
          setSuggestedPriceMeta(null);
        }
      } catch (err) {
        toast.error(extractApiError(err, "Barcode lookup failed. You can still enter details manually."));
      } finally {
        setLookingUp(false);
      }
    },
    [editing, lastLookedUp, applyCatalogPrefill, applyExternalPrefill]
  );

  useEffect(() => {
    if (!open) return;
    setMinStockError(null);
    setLookupResult(null);
    setLastLookedUp("");
    setLinkedCatalogId(null);
    setSuggestedPriceMeta(null);
    setSuggestedPurchaseMeta(null);
    setIdempotencyKey(makeIdemKey());
    setNewBarcodeInput("");
    setProductBarcodes(editing?.barcodes ?? []);

    if (editing) {
      if (editing.images && editing.images.length > 0) {
        setImages(
          editing.images.slice(0, 3).map((img) => ({
            image_url: img.image_url,
            image_path: img.image_path ?? null,
            isNew: false,
          }))
        );
      } else if (editing.image_url) {
        setImages([{ image_url: editing.image_url, image_path: null, isNew: false }]);
      } else {
        setImages([]);
      }
      setForm({
        name: editing.name,
        barcode: editing.barcode ?? "",
        no_barcode: !editing.barcode,
        brand: "",
        size_label: "",
        sku: editing.sku ?? "",
        category_id: String(editing.category_id),
        description: editing.description ?? "",
        price: String(editing.price),
        purchase_price: String(editing.purchase_price),
        unit: editing.unit,
        min_stock: String(editing.min_stock),
        initial_stock: String(editing.available_quantity),
        image_url: editing.image_url ?? "",
      });
      setLinkedCatalogId(editing.catalog_product_id ?? null);
      setScannedLabel(
        editing.barcode ? `${inferBarcodeType(editing.barcode)} ${editing.barcode}` : null
      );
      return;
    }

    if (prefillCatalog) {
      setImages(
        prefillCatalog.image_url
          ? [{ image_url: prefillCatalog.image_url, image_path: null, isNew: false }]
          : []
      );
      setForm({
        ...EMPTY_FORM,
        barcode: prefillCatalog.barcode,
        category_id: prefillCatalog.suggested_category_id
          ? String(prefillCatalog.suggested_category_id)
          : "",
      });
      setLookupResult({
        source: "catalog",
        barcode: prefillCatalog.barcode,
        shop_product: null,
        catalog_product: prefillCatalog,
        external_product: null,
        message: "Product found in catalog.",
      });
      setLastLookedUp(prefillCatalog.barcode);
      applyCatalogPrefill(prefillCatalog);
      return;
    }

    if (prefillExternal) {
      setForm({
        ...EMPTY_FORM,
        barcode: prefillExternal.barcode,
        category_id: prefillExternal.suggested_category_id
          ? String(prefillExternal.suggested_category_id)
          : "",
      });
      setLookupResult({
        source: "external",
        barcode: prefillExternal.barcode,
        shop_product: null,
        catalog_product: null,
        external_product: prefillExternal,
        message: "Found online. Please check the details before saving.",
      });
      setLastLookedUp(prefillExternal.barcode);
      applyExternalPrefill(prefillExternal);
      return;
    }

    if (initialLookupResult) {
      const code = normalizeBarcode(initialLookupResult.barcode || initialBarcode);
      setForm({
        ...EMPTY_FORM,
        barcode: code,
        category_id: "",
      });
      setLookupResult(initialLookupResult);
      setLastLookedUp(code);
      setScannedLabel(code ? `${inferBarcodeType(code)} ${code}` : null);
      if (initialLookupResult.source === "catalog" && initialLookupResult.catalog_product) {
        applyCatalogPrefill(initialLookupResult.catalog_product);
      } else if (
        initialLookupResult.source === "external" &&
        initialLookupResult.external_product
      ) {
        applyExternalPrefill(initialLookupResult.external_product);
      }
      return;
    }

    const prefill = normalizeBarcode(initialBarcode);
    setImages([]);
    setForm({
      ...EMPTY_FORM,
      barcode: prefill,
      category_id: "",
    });
    setScannedLabel(prefill ? `${inferBarcodeType(prefill)} ${prefill}` : null);
    if (prefill) {
      void runLookup(prefill, true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, editing, prefillCatalog, prefillExternal, initialLookupResult, initialBarcode]);

  const validateClientImage = (file: File): string | null => {
    if (!ALLOWED_TYPES.includes(file.type.toLowerCase())) {
      return `"${file.name}": Only JPG, PNG, and WEBP images are allowed.`;
    }
    if (file.size > MAX_FILE_BYTES) {
      return `"${file.name}" exceeds the 5 MB limit.`;
    }
    return null;
  };

  const handleAddImages = async (event: ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (selected.length === 0) return;

    if (images.length + selected.length > MAX_IMAGES) {
      toast.error(`You can upload at most ${MAX_IMAGES} images per product.`);
      return;
    }
    for (const file of selected) {
      const err = validateClientImage(file);
      if (err) {
        toast.error(err);
        return;
      }
    }

    setUploading(true);
    try {
      const uploaded: Array<{ image_url: string; image_path: string | null; isNew: boolean }> = [];
      for (const file of selected) {
        const res = await uploadProductImageWithPath(file);
        uploaded.push({ image_url: res.image_url, image_path: res.image_path, isNew: true });
      }
      setImages((prev) => {
        const next = [...prev, ...uploaded].slice(0, MAX_IMAGES);
        setForm((f) => ({ ...f, image_url: next[0]?.image_url ?? "" }));
        return next;
      });
      toast.success(
        uploaded.length === 1 ? "Image uploaded." : `${uploaded.length} images uploaded.`
      );
    } catch (err) {
      toast.error(extractApiError(err, "Image upload failed."));
    } finally {
      setUploading(false);
    }
  };

  const handleReplaceImage = async (index: number, event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const err = validateClientImage(file);
    if (err) {
      toast.error(err);
      return;
    }

    setUploading(true);
    try {
      const res = await uploadProductImageWithPath(file);
      const old = images[index];
      if (old?.isNew && old.image_path) {
        void deleteUploadedProductImage(old.image_path).catch(() => {});
      }
      setImages((prev) => {
        const next = prev.map((img, i) =>
          i === index ? { image_url: res.image_url, image_path: res.image_path, isNew: true } : img
        );
        setForm((f) => ({ ...f, image_url: next[0]?.image_url ?? "" }));
        return next;
      });
      toast.success("Image replaced.");
    } catch (e) {
      toast.error(extractApiError(e, "Could not replace image."));
    } finally {
      setUploading(false);
    }
  };

  const handleRemoveImage = (index: number) => {
    const target = images[index];
    if (target?.isNew && target.image_path) {
      void deleteUploadedProductImage(target.image_path).catch(() => {});
    }
    setImages((prev) => {
      const next = prev.filter((_, i) => i !== index);
      setForm((f) => ({ ...f, image_url: next[0]?.image_url ?? "" }));
      return next;
    });
  };

  const handleMakeMainImage = (index: number) => {
    if (index <= 0 || index >= images.length) return;
    setImages((prev) => {
      const chosen = prev[index];
      const next = [chosen, ...prev.filter((_, i) => i !== index)];
      setForm((f) => ({ ...f, image_url: next[0]?.image_url ?? "" }));
      return next;
    });
  };

  // Live duplicate-in-shop guard
  const blockedByExistingShop =
    !editing && !form.no_barcode && lookupResult?.source === "shop";

  // Live non-blocking warnings
  const sellingNum = form.price.trim() !== "" ? Number(form.price) : NaN;
  const purchaseNum =
    form.purchase_price.trim() !== "" ? Number(form.purchase_price) : NaN;
  const initStockNum = form.initial_stock.trim() !== "" ? Number(form.initial_stock) : 0;
  const minStockNum = form.min_stock.trim() !== "" ? Number(form.min_stock) : NaN;

  const belowCostWarning =
    !Number.isNaN(sellingNum) &&
    !Number.isNaN(purchaseNum) &&
    sellingNum >= 0 &&
    purchaseNum >= 0 &&
    sellingNum < purchaseNum;

  const minAboveInitWarning =
    !editing &&
    !Number.isNaN(minStockNum) &&
    !Number.isNaN(initStockNum) &&
    minStockNum > initStockNum;

  const handleSave = async (
    event: FormEvent<HTMLFormElement> | null,
    addToBillAfter = false
  ) => {
    if (event) event.preventDefault();
    setMinStockError(null);

    if (blockedByExistingShop) {
      toast.error("This barcode is already in your shop.");
      return;
    }

    if (!form.name.trim() || form.name.trim().length < 2) {
      toast.error("Please enter a product name (at least 2 characters).");
      return;
    }

    if (!form.category_id) {
      toast.error("Please select a category.");
      return;
    }

    const cleanBarcode = form.no_barcode ? null : normalizeBarcode(form.barcode) || null;
    if (!form.no_barcode && !cleanBarcode) {
      toast.error("Scan or enter a barcode, or check 'This product has no barcode'.");
      return;
    }

    if (form.price.trim() === "" || Number.isNaN(sellingNum) || sellingNum < 0) {
      toast.error("Selling price must be 0 or greater.");
      return;
    }
    if (
      form.purchase_price.trim() === "" ||
      Number.isNaN(purchaseNum) ||
      purchaseNum < 0
    ) {
      toast.error("Purchase price must be 0 or greater.");
      return;
    }

    if (form.min_stock.trim() === "") {
      setMinStockError("Minimum stock limit is required.");
      toast.error("Please enter a minimum stock limit (0 or more).");
      return;
    }
    if (!Number.isInteger(minStockNum) || minStockNum < 0) {
      setMinStockError("Minimum stock limit must be a whole number (0 or more).");
      toast.error("Minimum stock limit must be 0 or more.");
      return;
    }

    setSaving(true);
    const imagesPayload = images.slice(0, MAX_IMAGES).map((img, idx) => ({
      image_url: img.image_url,
      image_path: img.image_path,
      position: idx,
    }));
    try {
      let saved: Product;
      if (editing) {
        saved = await updateProduct(editing.id, {
          name: form.name.trim(),
          barcode: cleanBarcode,
          sku: form.sku.trim() || null,
          category_id: Number(form.category_id),
          description: form.description.trim() || null,
          price: form.price.trim(),
          purchase_price: form.purchase_price.trim(),
          unit: form.unit.trim() || "unit",
          min_stock: minStockNum,
          image_url: imagesPayload[0]?.image_url ?? null,
          images: imagesPayload,
        });
        toast.success(
          `Updated '${saved.name}'${saved.barcode ? ` (barcode: ${saved.barcode})` : ""}.`
        );
      } else {
        const isCatalogActivation = Boolean(linkedCatalogId && lookupResult?.source === "catalog");
        if (!Number.isInteger(initStockNum) || initStockNum < (isCatalogActivation ? 1 : 0)) {
          toast.error(
            isCatalogActivation
              ? "Initial stock must be at least 1 when activating a catalog product."
              : "Initial stock must be a whole number (0 or more)."
          );
          setSaving(false);
          return;
        }
        const lookupSource =
          form.no_barcode
            ? "none"
            : lookupResult?.source === "catalog"
              ? "catalog"
              : lookupResult?.source === "external"
                ? "external"
                : "not_found";

        saved = await createProduct({
          name: form.name.trim(),
          barcode: cleanBarcode,
          no_barcode: form.no_barcode,
          sku: form.sku.trim() || undefined,
          category_id: Number(form.category_id),
          description: form.description.trim() || undefined,
          price: form.price.trim(),
          purchase_price: form.purchase_price.trim(),
          unit: form.unit.trim() || "unit",
          min_stock: minStockNum,
          initial_stock: initStockNum,
          image_url: imagesPayload[0]?.image_url ?? null,
          images: imagesPayload,
          catalog_product_id: linkedCatalogId,
          brand: form.brand.trim() || null,
          size_label: form.size_label.trim() || null,
          suggested_price: suggestedPriceMeta,
          suggested_purchase_price: suggestedPurchaseMeta,
          lookup_source: lookupSource,
          idempotency_key: idempotencyKey || undefined,
        });
        toast.success(
          `Created '${saved.name}'${saved.barcode ? ` (barcode: ${saved.barcode})` : ""}.`
        );
      }
      onOpenChange(false);
      if (addToBillAfter && onSaveAndAddToBill) {
        await onSaveAndAddToBill(saved);
      }
      await onSaved(saved);
    } catch (err) {
      toast.error(extractApiError(err, "Could not save product."));
    } finally {
      setSaving(false);
    }
  };

  const renderBanner = () => {
    if (editing || form.no_barcode || !lookupResult) return null;

    if (lookupResult.source === "shop" && lookupResult.shop_product) {
      const sp = lookupResult.shop_product;
      const isPast = sp.status === "past";
      return (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3.5 text-sm text-amber-950 space-y-2">
          <div className="flex items-start gap-2">
            <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0 text-amber-700" />
            <div className="space-y-0.5">
              <p className="font-semibold">
                {isPast
                  ? `This is a past product: ${sp.name}`
                  : `Already in your shop: ${sp.name}`}
              </p>
              <p className="text-xs text-amber-900">
                {isPast
                  ? "This product was moved to Past Products. Duplicate creation is blocked."
                  : `Current stock: ${sp.sellable_quantity} units · Price: ₹${sp.price}. Duplicate creation is blocked.`}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2 pl-6">
            {role === "manager" ? (
              isPast ? (
                <Button
                  type="button"
                  size="sm"
                  onClick={() => {
                    onOpenChange(false);
                    if (onRestockPastProduct) onRestockPastProduct(sp.id);
                    else navigate("/manager/products?tab=past");
                  }}
                >
                  Restock
                </Button>
              ) : (
                <>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      onOpenChange(false);
                      if (onOpenExistingProduct) onOpenExistingProduct(sp.id);
                      else navigate("/manager/products");
                    }}
                  >
                    Open product
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => {
                      onOpenChange(false);
                      if (onRestockPastProduct) onRestockPastProduct(sp.id);
                      else navigate("/manager/inventory");
                    }}
                  >
                    Restock
                  </Button>
                </>
              )
            ) : isPast ? (
              <span className="text-xs font-medium text-amber-900">
                Ask the manager to restock it.
              </span>
            ) : (
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  onOpenChange(false);
                  navigate("/employee/inventory");
                }}
              >
                View in inventory
              </Button>
            )}
          </div>
        </div>
      );
    }

    if (lookupResult.source === "catalog") {
      return (
        <div className="flex items-start gap-2 rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-950">
          <CheckCircle2 className="h-4 w-4 mt-0.5 shrink-0 text-emerald-700" />
          <div>
            <p className="font-semibold">Product found in catalog</p>
            <p className="text-xs text-emerald-900">
              Details are prefilled below. Enter your shop price, stock quantity, and minimum limit.
            </p>
          </div>
        </div>
      );
    }

    if (lookupResult.source === "external") {
      return (
        <div className="flex items-start gap-2 rounded-lg border border-yellow-300 bg-yellow-50 p-3 text-sm text-yellow-950">
          <Globe className="h-4 w-4 mt-0.5 shrink-0 text-yellow-700" />
          <div>
            <p className="font-semibold">
              Found online. Please check the details before saving
            </p>
            <p className="text-xs text-yellow-900">
              Source: {lookupResult.external_product?.provider ?? "external"} (unverified). Review name, category, and image before saving.
            </p>
          </div>
        </div>
      );
    }

    return (
      <div className="space-y-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-blue-950">
        <div className="flex items-start gap-2">
          <Info className="h-4 w-4 mt-0.5 shrink-0 text-blue-700" />
          <div>
            <p className="font-semibold">
              Not found. Enter the details manually. It will be saved for future scans.
            </p>
            {role === "employee" && (
              <p className="text-xs text-blue-900 mt-0.5">
                If this is a real packet barcode for an existing item, ask the manager to link this barcode.
              </p>
            )}
          </div>
        </div>
        {role === "manager" && form.barcode.trim() && (
          <div className="pl-6">
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="bg-white"
              onClick={() => setLinkDialogOpen(true)}
            >
              <Link2 className="h-3.5 w-3.5" />
              Link this barcode to an existing product
            </Button>
          </div>
        )}
      </div>
    );
  };

  const formBody = (
    <form onSubmit={(e) => void handleSave(e, false)} noValidate className="space-y-4">
      {/* STEP 1: Barcode */}
      <div className="rounded-lg border bg-muted/20 p-3.5 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <Label htmlFor="shared-prod-barcode" className="text-xs font-semibold uppercase tracking-wide">
            Step 1: Barcode
          </Label>
          {!editing && (
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer">
              <input
                type="checkbox"
                checked={form.no_barcode}
                onChange={(e) => {
                  const checked = e.target.checked;
                  setForm((prev) => ({
                    ...prev,
                    no_barcode: checked,
                    barcode: checked ? "" : prev.barcode,
                  }));
                  if (checked) {
                    setLookupResult(null);
                    setScannedLabel(null);
                    setLinkedCatalogId(null);
                  }
                }}
              />
              This product has no barcode
            </label>
          )}
        </div>

        {!form.no_barcode && (
          <div className="space-y-1.5">
            <div className="flex gap-2">
              <Input
                id="shared-prod-barcode"
                type="text"
                inputMode="text"
                value={form.barcode}
                onChange={(e) => {
                  const val = normalizeBarcode(e.target.value);
                  setForm((prev) => ({ ...prev, barcode: val }));
                  setScannedLabel(null);
                  if (!editing) {
                    setLookupResult(null);
                    setLinkedCatalogId(null);
                  }
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !editing) {
                    e.preventDefault();
                    void runLookup(form.barcode, true);
                  }
                }}
                onBlur={() => {
                  if (!editing && form.barcode.trim()) {
                    void runLookup(form.barcode);
                  }
                }}
                placeholder="Scan or type barcode (Enter to lookup)"
                className="font-mono"
              />
              <Button
                type="button"
                variant="outline"
                onClick={() => setScannerOpen(true)}
                title={form.barcode ? "Rescan barcode" : "Scan barcode with camera"}
              >
                {form.barcode ? (
                  <RotateCcw className="h-4 w-4" />
                ) : (
                  <Camera className="h-4 w-4" />
                )}
                <span className="hidden sm:inline">
                  {form.barcode ? "Rescan" : "Scan"}
                </span>
              </Button>
              {!editing && (
                <Button
                  type="button"
                  variant="secondary"
                  disabled={lookingUp || !form.barcode.trim()}
                  onClick={() => void runLookup(form.barcode, true)}
                >
                  {lookingUp ? <Loader2 className="h-4 w-4 animate-spin" /> : "Lookup"}
                </Button>
              )}
            </div>
            {lookingUp && (
              <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Checking shop, catalog, and online registries...
              </p>
            )}
            {scannedLabel && !lookingUp && (
              <p className="flex items-center gap-1 text-xs font-mono text-emerald-700">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                {scannedLabel}
              </p>
            )}
          </div>
        )}

        {editing && role === "manager" && (
          <div className="border-t pt-2.5 mt-2 space-y-2">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
              Linked Barcodes ({productBarcodes.length})
            </p>
            <div className="flex flex-wrap gap-1.5">
              {productBarcodes.map((bc) => (
                <Badge
                  key={bc.id}
                  variant="outline"
                  className="font-mono text-xs gap-1.5 pr-1"
                >
                  <span>{bc.barcode}</span>
                  <span className="text-[10px] text-muted-foreground">
                    {bc.barcode_type}
                  </span>
                  {productBarcodes.length > 1 && (
                    <button
                      type="button"
                      disabled={updatingBarcodes}
                      onClick={async () => {
                        setUpdatingBarcodes(true);
                        try {
                          await unlinkProductBarcode(editing.id, bc.id);
                          setProductBarcodes((prev) =>
                            prev.filter((item) => item.id !== bc.id)
                          );
                          toast.success(`Removed barcode ${bc.barcode}.`);
                        } catch (err) {
                          toast.error(extractApiError(err, "Could not remove barcode."));
                        } finally {
                          setUpdatingBarcodes(false);
                        }
                      }}
                      className="rounded p-0.5 text-muted-foreground hover:text-destructive"
                      title="Remove barcode"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  )}
                </Badge>
              ))}
            </div>
            <div className="flex gap-2">
              <Input
                placeholder="Add another barcode (e.g. real EAN-13)..."
                value={newBarcodeInput}
                onChange={(e) => setNewBarcodeInput(normalizeBarcode(e.target.value))}
                className="h-8 font-mono text-xs"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-8"
                disabled={updatingBarcodes || !newBarcodeInput.trim()}
                onClick={async () => {
                  const code = normalizeBarcode(newBarcodeInput);
                  if (!code) return;
                  setUpdatingBarcodes(true);
                  try {
                    const added = await linkProductBarcode(editing.id, code);
                    setProductBarcodes((prev) => [...prev, added]);
                    setNewBarcodeInput("");
                    toast.success(`Added barcode ${added.barcode}.`);
                  } catch (err) {
                    toast.error(extractApiError(err, "Could not add barcode."));
                  } finally {
                    setUpdatingBarcodes(false);
                  }
                }}
              >
                <Plus className="h-3.5 w-3.5" />
                Add
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* STEP 2: Result banner */}
      {renderBanner()}

      {/* STEP 3: Form fields */}
      <fieldset disabled={blockedByExistingShop} className="space-y-4 disabled:opacity-60">
        <div className="space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <div>
              <Label>Product Images (optional, up to 3)</Label>
              <p className="text-[11px] text-muted-foreground">
                JPG, PNG, or WEBP · max 5 MB each · First image is the main display photo.
              </p>
            </div>
            <span className="text-xs font-mono text-muted-foreground">
              {images.length}/{MAX_IMAGES}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-3">
            {images.map((img, idx) => (
              <div
                key={`${img.image_url}-${idx}`}
                className={`relative rounded-lg border overflow-hidden bg-muted ${
                  idx === 0 ? "border-primary ring-1 ring-primary/30" : ""
                }`}
              >
                <img
                  src={resolveMediaUrl(img.image_url) ?? ""}
                  alt={`Product ${idx + 1}`}
                  className="h-24 w-full object-cover"
                />
                {idx === 0 && (
                  <span className="absolute left-1.5 top-1.5 rounded bg-primary px-1.5 py-0.5 text-[9px] font-semibold uppercase text-primary-foreground">
                    Main
                  </span>
                )}
                <div className="flex items-center justify-between gap-1 bg-background/95 p-1 border-t">
                  <label className="cursor-pointer text-[10px] font-medium text-primary hover:underline px-1">
                    Replace
                    <input
                      type="file"
                      accept="image/jpeg,image/png,image/webp"
                      className="hidden"
                      disabled={uploading}
                      onChange={(e) => void handleReplaceImage(idx, e)}
                    />
                  </label>
                  <div className="flex items-center gap-0.5">
                    {idx > 0 && (
                      <button
                        type="button"
                        onClick={() => handleMakeMainImage(idx)}
                        className="p-0.5 text-muted-foreground hover:text-amber-600 cursor-pointer"
                        title="Set as main image"
                      >
                        <Star className="h-3.5 w-3.5" />
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => handleRemoveImage(idx)}
                      className="p-0.5 text-muted-foreground hover:text-destructive cursor-pointer"
                      title="Remove image"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            ))}

            {images.length < MAX_IMAGES && (
              <label
                className={`flex h-[122px] flex-col items-center justify-center gap-1 rounded-lg border border-dashed bg-muted/30 text-center text-xs text-muted-foreground hover:border-primary hover:text-primary transition-colors cursor-pointer ${
                  uploading ? "opacity-50 pointer-events-none" : ""
                }`}
              >
                {uploading ? (
                  <Loader2 className="h-5 w-5 animate-spin" />
                ) : (
                  <ImagePlus className="h-5 w-5" />
                )}
                <span className="text-[11px] font-medium">
                  {uploading ? "Uploading..." : "Add image"}
                </span>
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  multiple
                  className="hidden"
                  disabled={uploading}
                  onChange={(e) => void handleAddImages(e)}
                />
              </label>
            )}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
          <div className="space-y-1 sm:col-span-2">
            <Label htmlFor="shared-prod-name">Product Name *</Label>
            <Input
              id="shared-prod-name"
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="e.g. Lays Classic Chips"
            />
          </div>

          <div className="space-y-1">
            <Label htmlFor="shared-prod-brand">Brand (optional)</Label>
            <Input
              id="shared-prod-brand"
              value={form.brand}
              onChange={(e) => setForm({ ...form, brand: e.target.value })}
              placeholder="e.g. Lay's"
            />
          </div>

          <div className="space-y-1">
            <Label htmlFor="shared-prod-size">Size / Pack (optional)</Label>
            <Input
              id="shared-prod-size"
              value={form.size_label}
              onChange={(e) => setForm({ ...form, size_label: e.target.value })}
              placeholder="e.g. 52 g / 1 L"
            />
          </div>

          <div className="space-y-1">
            <Label htmlFor="shared-prod-category">Category *</Label>
            <select
              id="shared-prod-category"
              required
              value={form.category_id}
              onChange={(e) => setForm({ ...form, category_id: e.target.value })}
              className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <option value="">Select category</option>
              {categories.map((cat) => (
                <option key={cat.id} value={cat.id}>
                  {cat.name}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <Label htmlFor="shared-prod-unit">Unit</Label>
            <Input
              id="shared-prod-unit"
              value={form.unit}
              onChange={(e) => setForm({ ...form, unit: e.target.value })}
              placeholder="unit / pack / 500ml"
            />
          </div>

          <div className="space-y-1">
            <Label htmlFor="shared-prod-price">Selling Price (₹) *</Label>
            <Input
              id="shared-prod-price"
              type="number"
              step="0.01"
              min="0"
              required
              value={form.price}
              onChange={(e) => setForm({ ...form, price: e.target.value })}
              placeholder="30.00"
            />
          </div>

          <div className="space-y-1">
            <Label htmlFor="shared-prod-purchase-price">Purchase Price (₹) *</Label>
            <Input
              id="shared-prod-purchase-price"
              type="number"
              step="0.01"
              min="0"
              required
              value={form.purchase_price}
              onChange={(e) => setForm({ ...form, purchase_price: e.target.value })}
              placeholder="24.00"
            />
          </div>

          {belowCostWarning && (
            <div className="sm:col-span-2 flex items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              Warning: Selling price is lower than purchase price. You can still save if intentional.
            </div>
          )}

          {!editing && (
            <div className="space-y-1">
              <Label htmlFor="shared-prod-init-stock">Initial Stock Quantity *</Label>
              <Input
                id="shared-prod-init-stock"
                type="number"
                min="0"
                step="1"
                required
                value={form.initial_stock}
                onChange={(e) => setForm({ ...form, initial_stock: e.target.value })}
                placeholder="100"
              />
            </div>
          )}

          <div className="space-y-1">
            <Label htmlFor="shared-prod-min-stock">Minimum Stock Limit *</Label>
            <Input
              id="shared-prod-min-stock"
              type="number"
              min="0"
              step="1"
              required
              value={form.min_stock}
              onChange={(e) => {
                setForm({ ...form, min_stock: e.target.value });
                setMinStockError(null);
              }}
              placeholder="20"
            />
            {minStockError && (
              <p className="text-xs text-destructive font-medium">{minStockError}</p>
            )}
          </div>

          {minAboveInitWarning && (
            <div className="sm:col-span-2 flex items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              Warning: Minimum limit ({minStockNum}) is higher than initial stock ({initStockNum}). A low-stock alert will trigger right away.
            </div>
          )}

          {!editing && !Number.isNaN(minStockNum) && (
            <div className="sm:col-span-2 flex items-center gap-2 rounded-md border border-blue-200 bg-blue-50/70 px-3 py-2 text-xs text-blue-950">
              <PackageCheck className="h-4 w-4 shrink-0 text-blue-700" />
              <span>
                <strong>Inventory preview:</strong> {Math.max(0, initStockNum || 0)} units. Low stock alert when stock reaches{" "}
                <strong>{Math.max(0, minStockNum)}</strong> units.
              </span>
            </div>
          )}

          <div className="space-y-1 sm:col-span-2">
            <Label htmlFor="shared-prod-desc">Description (optional)</Label>
            <Input
              id="shared-prod-desc"
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              placeholder="Short product description"
            />
          </div>
        </div>
      </fieldset>

      <div className="flex flex-wrap items-center justify-end gap-2 pt-2 border-t">
        <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
          Cancel
        </Button>
        {showSaveAndAddToBill && !editing && (
          <Button
            type="submit"
            variant={blockedByExistingShop ? "secondary" : "outline"}
            disabled={saving || uploading || blockedByExistingShop}
          >
            {saving ? "Saving..." : "Save"}
          </Button>
        )}
        {showSaveAndAddToBill && !editing ? (
          <Button
            type="button"
            disabled={saving || uploading || blockedByExistingShop}
            onClick={() => void handleSave(null, true)}
          >
            {saving ? "Saving..." : "Save and add to bill"}
          </Button>
        ) : (
          <Button
            type="submit"
            disabled={saving || uploading || blockedByExistingShop}
          >
            {saving ? "Saving..." : editing ? "Save Changes" : "Save Product"}
          </Button>
        )}
      </div>
    </form>
  );

  const scannerElement = (
    <>
      <BarcodeCameraScanner
        open={scannerOpen}
        onOpenChange={setScannerOpen}
        onDetected={(code, _prod, btype) => {
          const norm = normalizeBarcode(code);
          const label = `${inferBarcodeType(norm, btype)} ${norm}`;
          setForm((prev) => ({ ...prev, barcode: norm, no_barcode: false }));
          setScannedLabel(label);
          if (!editing) {
            void runLookup(norm, true);
          }
        }}
      />
      {role === "manager" && (
        <LinkBarcodeDialog
          open={linkDialogOpen}
          onOpenChange={setLinkDialogOpen}
          barcode={form.barcode}
          onLinked={async (_name, code) => {
            await runLookup(code, true);
          }}
        />
      )}
    </>
  );

  if (variant === "drawer") {
    if (!open) return null;
    return (
      <>
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/40"
          role="dialog"
          aria-modal="true"
        >
          <div className="relative h-full w-full max-w-xl overflow-y-auto bg-white p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between border-b pb-3">
              <div>
                <h2 className="text-lg font-bold tracking-tight">Add this product</h2>
                <p className="text-xs text-muted-foreground">
                  Fill in shop price, stock, and limit to save and optionally bill right away.
                </p>
              </div>
              <button
                type="button"
                aria-label="Close drawer"
                onClick={() => onOpenChange(false)}
                className="rounded-md p-1.5 text-muted-foreground hover:bg-muted"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            {formBody}
          </div>
        </div>
        {scannerElement}
      </>
    );
  }

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="max-w-2xl max-h-[92vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{editing ? "Edit Product" : "Add Product"}</DialogTitle>
            <DialogDescription>
              {editing
                ? "Update product details. Stock quantities are changed from the Inventory page."
                : "Scan a barcode to auto-fill from the catalog or online, then enter your price and stock."}
            </DialogDescription>
            {editing && editing.created_by_name && (
              <p className="text-xs font-medium text-muted-foreground pt-1">
                Added by <span className="text-foreground">{editing.created_by_name}</span> on{" "}
                {new Date(editing.created_at).toLocaleString("en-IN")}
              </p>
            )}
          </DialogHeader>
          {formBody}
          <DialogFooter className="hidden" />
        </DialogContent>
      </Dialog>
      {scannerElement}
    </>
  );
}
