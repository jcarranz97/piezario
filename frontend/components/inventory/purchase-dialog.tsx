"use client";

import { Button, Checkbox, Label, Modal } from "@heroui/react";
import { useState } from "react";

import { savePurchaseAction } from "@/actions/inventory.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { Purchase } from "@/lib/types";

import { Field, amount, text, useSave } from "./fields";

/** Record or edit one purchase of a supply (FR-117). */
export function PurchaseDialog({
  catalogId,
  slug,
  supplyKey,
  purchase,
  onClose,
}: {
  catalogId: string;
  slug: string;
  supplyKey: string;
  purchase: Purchase | null;
  onClose: () => void;
}) {
  const { dict } = useI18n();
  const t = dict.inventory.purchases;
  const { pending, error, run } = useSave();
  const [date, setDate] = useState(purchase?.purchased_on ?? new Date().toISOString().slice(0, 10));
  const [price, setPrice] = useState(text(purchase?.package_price && Number(purchase.package_price)));
  const [qty, setQty] = useState(text(purchase?.package_quantity && Number(purchase.package_quantity)) || "1");
  const [link, setLink] = useState(purchase?.url ?? "");
  const [notes, setNotes] = useState(purchase?.notes ?? "");
  const [counts, setCounts] = useState(purchase?.counts_toward_price ?? true);

  const save = () =>
    run(
      () =>
        savePurchaseAction(catalogId, slug, supplyKey, purchase?.id ?? null, {
          purchased_on: date || null,
          package_price: amount(price),
          package_quantity: amount(qty),
          url: link.trim() || null,
          notes: notes.trim() || null,
          counts_toward_price: counts,
        }),
      onClose,
    );

  return (
    <Modal.Backdrop isOpen onOpenChange={(open) => !open && onClose()}>
      <Modal.Container>
        <Modal.Dialog className="w-full sm:max-w-[520px]">
          <Modal.Header>
            <Modal.Heading>{purchase ? t.edit : t.add}</Modal.Heading>
          </Modal.Header>
          <Modal.Body className="flex flex-col gap-4">
            <FormAlert error={error} />
            <Field label={t.date} value={date} onChange={setDate} type="date" optional />
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={t.packagePrice} value={price} onChange={setPrice} numeric />
              <Field label={t.packageQty} value={qty} onChange={setQty} numeric help={t.packageQtyHelp} />
            </div>
            <Field label={t.url} value={link} onChange={setLink} type="url" optional placeholder="https://" />
            <Field label={t.notes} value={notes} onChange={setNotes} optional multiline help={t.notesHelp} />
            <Checkbox isSelected={counts} onChange={setCounts}>
              <Checkbox.Content>
                <Checkbox.Control>
                  <Checkbox.Indicator />
                </Checkbox.Control>
                <Label>{t.counts}</Label>
              </Checkbox.Content>
            </Checkbox>
            <p className="-mt-2 text-xs text-muted">{t.countsHelp}</p>
          </Modal.Body>
          <Modal.Footer>
            <Button variant="tertiary" onPress={onClose}>
              {dict.common.cancel}
            </Button>
            <Button isDisabled={pending} onPress={save}>
              {dict.common.save}
            </Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
