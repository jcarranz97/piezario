"use client";

import { Button, Input, Modal } from "@heroui/react";
import { useState } from "react";
import { LuPlus, LuTrash2 } from "react-icons/lu";

import { deleteFilamentAction, saveFilamentAction } from "@/actions/inventory.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { Filament, FilamentColor } from "@/lib/types";

import { Field, amount, text, useSave } from "./fields";

const HEX = /^#[0-9a-fA-F]{6}$/;

/** Add or edit a filament product and the colors stocked (FR-113, FR-114). */
export function FilamentDialog({
  catalogId,
  slug,
  filament,
  materials,
  isOpen,
  onClose,
}: {
  catalogId: string;
  slug: string;
  filament: Filament | null;
  materials: string[];
  isOpen: boolean;
  onClose: () => void;
}) {
  const { dict } = useI18n();
  const t = dict.inventory.filaments;
  const { pending, error, run } = useSave();
  const [name, setName] = useState(filament?.name ?? "");
  const [material, setMaterial] = useState(filament?.material ?? "");
  const [brand, setBrand] = useState(filament?.brand ?? "");
  const [price, setPrice] = useState(text(filament?.price_per_kg && Number(filament.price_per_kg)));
  const [notes, setNotes] = useState(filament?.notes ?? "");
  const [colors, setColors] = useState<FilamentColor[]>(filament?.colors ?? []);

  const setColor = (index: number, change: Partial<FilamentColor>) =>
    setColors((all) => all.map((c, i) => (i === index ? { ...c, ...change } : c)));

  const save = () =>
    run(
      () =>
        saveFilamentAction(catalogId, slug, filament?.key ?? null, {
          name: name.trim(),
          material: material.trim() || null,
          brand: brand.trim() || null,
          price_per_kg: amount(price),
          notes: notes.trim() || null,
          colors: colors
            .map((c) => ({ name: c.name.trim(), hex: c.hex?.trim() || null }))
            .filter((c) => c.name || c.hex),
        }),
      onClose,
    );

  return (
    <Modal.Backdrop isOpen={isOpen} onOpenChange={(open) => !open && onClose()}>
      <Modal.Container>
        <Modal.Dialog className="w-full sm:max-w-[600px]">
          <Modal.Header>
            <Modal.Heading>{filament ? t.edit : t.add}</Modal.Heading>
          </Modal.Header>
          <Modal.Body className="flex flex-col gap-4">
            <FormAlert error={error} />
            <Field label={t.name} value={name} onChange={setName} placeholder="PLA Basic" />
            <div className="grid gap-4 sm:grid-cols-2">
              <Field
                label={t.material}
                value={material}
                onChange={setMaterial}
                placeholder="PLA"
                help={t.materialHelp}
                list="filament-materials"
              />
              <Field label={t.brand} value={brand} onChange={setBrand} optional placeholder="Bambu Lab" />
            </div>
            <datalist id="filament-materials">
              {materials.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
            <Field label={t.pricePerKg} value={price} onChange={setPrice} optional numeric help={t.pricePerKgHelp} />
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium">{t.colors}</span>
              {colors.map((color, index) => (
                <div key={index} className="flex items-center gap-2">
                  <input
                    type="color"
                    aria-label={t.colorPick}
                    value={color.hex && HEX.test(color.hex) ? color.hex : "#cccccc"}
                    onChange={(event) => setColor(index, { hex: event.target.value })}
                    className="size-9 shrink-0 cursor-pointer rounded border border-separator bg-transparent"
                  />
                  <Input
                    aria-label={t.colorName}
                    placeholder={t.colorName}
                    value={color.name}
                    onChange={(event) => setColor(index, { name: event.target.value })}
                    className="flex-1"
                  />
                  <Input
                    aria-label={t.colorHex}
                    placeholder="#ffffff"
                    value={color.hex ?? ""}
                    onChange={(event) => setColor(index, { hex: event.target.value || null })}
                    className="w-28 font-mono"
                  />
                  <Button
                    isIconOnly
                    size="sm"
                    variant="ghost"
                    aria-label={dict.common.remove}
                    onPress={() => setColors((all) => all.filter((_, i) => i !== index))}
                  >
                    <LuTrash2 className="size-4" aria-hidden />
                  </Button>
                </div>
              ))}
              <Button
                size="sm"
                variant="tertiary"
                className="self-start"
                onPress={() => setColors((all) => [...all, { name: "", hex: null }])}
              >
                <LuPlus className="size-4" aria-hidden />
                {t.addColor}
              </Button>
            </div>
            <Field label={t.notes} value={notes} onChange={setNotes} optional multiline />
          </Modal.Body>
          <Modal.Footer className="justify-between">
            <div>
              {filament && (
                <Button
                  variant="danger-soft"
                  isDisabled={pending}
                  onPress={() => {
                    if (!window.confirm(t.deleteConfirm.replace("{name}", filament.name))) return;
                    run(() => deleteFilamentAction(catalogId, slug, filament.key), onClose);
                  }}
                >
                  {dict.common.delete}
                </Button>
              )}
            </div>
            <div className="flex gap-2">
              <Button variant="tertiary" onPress={onClose}>
                {dict.common.cancel}
              </Button>
              <Button isDisabled={pending || !name.trim()} onPress={save}>
                {dict.common.save}
              </Button>
            </div>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
