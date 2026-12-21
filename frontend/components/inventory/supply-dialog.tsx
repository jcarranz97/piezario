"use client";

import { Button, Modal } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { saveSupplyAction } from "@/actions/inventory.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { Supply } from "@/lib/types";
import { supplyUrl } from "@/lib/urls";

import { Field, amount, useSave } from "./fields";

/** Add a supply, with its first purchase, or edit one (FR-116). */
export function SupplyDialog({
  catalogId,
  slug,
  supply,
  categories,
  isOpen,
  onClose,
}: {
  catalogId: string;
  slug: string;
  supply: Supply | null;
  categories: string[];
  isOpen: boolean;
  onClose: () => void;
}) {
  const { dict } = useI18n();
  const t = dict.inventory.supplies;
  const router = useRouter();
  const { pending, error, run } = useSave();
  const [name, setName] = useState(supply?.name ?? "");
  const [unit, setUnit] = useState(supply?.unit ?? "piece");
  const [category, setCategory] = useState(supply?.category ?? "");
  const [description, setDescription] = useState(supply?.description ?? "");
  const [price, setPrice] = useState("");
  const [qty, setQty] = useState("");
  const [link, setLink] = useState("");

  const save = () => {
    const fields = {
      name: name.trim(),
      unit: unit.trim() || "piece",
      category: category.trim() || null,
      description: description.trim() || null,
    };
    if (supply) {
      run(() => saveSupplyAction(catalogId, slug, supply.key, fields), onClose);
      return;
    }
    const first = amount(price)
      ? [
          {
            package_price: amount(price),
            package_quantity: amount(qty) ?? "1",
            url: link.trim() || null,
          },
        ]
      : [];
    run(
      () =>
        saveSupplyAction(catalogId, slug, null, {
          ...fields,
          purchases: first,
        }),
      (state) => {
        onClose();
        if (state.data?.key) router.push(supplyUrl(slug, state.data.key));
      },
    );
  };

  return (
    <Modal.Backdrop isOpen={isOpen} onOpenChange={(open) => !open && onClose()}>
      <Modal.Container>
        <Modal.Dialog className="w-full sm:max-w-[560px]">
          <Modal.Header>
            <Modal.Heading>{supply ? t.edit : t.add}</Modal.Heading>
          </Modal.Header>
          <Modal.Body className="flex flex-col gap-4">
            <FormAlert error={error} />
            <Field label={t.name} value={name} onChange={setName} placeholder={t.namePlaceholder} />
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={t.unit} value={unit} onChange={setUnit} help={t.unitHelp} />
              <Field label={t.category} value={category} onChange={setCategory} optional list="supply-categories" />
            </div>
            <datalist id="supply-categories">
              {categories.map((c) => (
                <option key={c} value={c} />
              ))}
            </datalist>
            <Field
              label={t.description}
              value={description}
              onChange={setDescription}
              optional
              multiline
              help={t.descriptionHelp}
            />
            {!supply && (
              <fieldset className="flex flex-col gap-3 rounded-lg border border-separator p-3">
                <legend className="px-1 text-sm font-medium">{t.firstPurchase}</legend>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label={t.packagePrice} value={price} onChange={setPrice} numeric optional />
                  <Field label={t.packageQty} value={qty} onChange={setQty} numeric placeholder="1" />
                </div>
                <Field label={t.url} value={link} onChange={setLink} optional type="url" placeholder="https://" />
              </fieldset>
            )}
          </Modal.Body>
          <Modal.Footer>
            <Button variant="tertiary" onPress={onClose}>
              {dict.common.cancel}
            </Button>
            <Button isDisabled={pending || !name.trim()} onPress={save}>
              {dict.common.save}
            </Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
