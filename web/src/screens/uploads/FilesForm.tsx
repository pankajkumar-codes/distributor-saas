import { useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type FormEvent } from "react";

import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { FilePicker } from "../../kit/FilePicker";
import { FILE_MAX, fileProblem } from "../../kit/limits";
import { MembersOnly } from "../../kit/SupportView";
import { acceptFor, ownInvoiceSection, SECTIONS, type Section } from "./sections";
import { sendFile, uploadsKey } from "./useUpload";

type Props = { businessId: string; section: Section; canUpload: boolean; hasFiles: boolean };

/**
 * The upload of one page (#949): one or several files at once, each sent straight to storage. On your own invoices a PDF
 * goes to the PDF reader and an Excel or CSV sheet to the sheet reader. The server decides everything about a file and
 * answers in words, in the list under this. Only the files that did not get through stay chosen, so Upload retries those.
 */
export function FilesForm({ businessId, section, canUpload, hasFiles }: Props) {
  const id = useId();
  const queryClient = useQueryClient();
  const choice = SECTIONS.find((s) => s.id === section) ?? SECTIONS[0];
  const input = useRef<HTMLInputElement>(null);
  const keys = useRef(new Map<File, { current: string }>()); // one idempotency key per chosen file
  const [files, setFiles] = useState<File[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const [failed, setFailed] = useState<{ name: string; message: string }[]>([]);
  const [sending, setSending] = useState(0); // which of the files is on its way, from 1
  const button = hasFiles ? "Add more files" : "Choose files";

  // #738: the type, an empty file and the size, before anything is sent; the server checks all three again.
  const problemOf = (f: File) => fileProblem(f, { maxBytes: FILE_MAX.file, endings: choice.types, typeWords: choice.typeWords });
  const choose = (picked: FileList | null) => {
    const chosen = Array.from(picked ?? []);
    keys.current = new Map(chosen.map((f) => [f, keys.current.get(f) ?? { current: crypto.randomUUID() }]));
    setFiles(chosen);
    setFailed([]);
    setProblems(chosen.flatMap((f) => (problemOf(f) ? [`${f.name}: ${problemOf(f)}`] : [])));
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (files.length === 0) return setProblems(["Choose a file first."]);
    if (problems.length > 0) return;
    setSending(1);
    const left: File[] = [];
    const errors: { name: string; message: string }[] = [];
    for (const [i, file] of files.entries()) {
      setSending(i + 1);
      try {
        await sendFile(businessId, section === "own_invoices_excel" ? ownInvoiceSection(file.name) : section, file, keys.current.get(file) ?? { current: crypto.randomUUID() });
      } catch (err) {
        const e2 = err as ApiError;
        left.push(file);
        errors.push({ name: file.name, message: e2.message || errorText(e2) });
      }
    }
    setSending(0);
    void queryClient.invalidateQueries({ queryKey: uploadsKey(businessId) }); // the list picks up the new files; the form does not wait for it
    setFiles(left);
    setFailed(errors);
    if (left.length === 0 && input.current) input.current.value = "";
  };

  if (!canUpload) {
    return (
      <MembersOnly>
        <p className="pad hint">Only an owner or admin can upload files.</p>
      </MembersOnly>
    );
  }
  return (
    <form onSubmit={submit} noValidate className="drop">
      <div className="field">
        <label htmlFor={`${id}-file`}>{button}</label>
        <FilePicker
          ref={input}
          button={button}
          id={`${id}-file`}
          multiple
          accept={acceptFor(choice)}
          aria-invalid={problems.length > 0 ? true : undefined}
          aria-describedby={problems.length > 0 ? `${id}-problem` : undefined}
          onChange={(e) => choose(e.target.files)}
        />
        {problems.length > 0 && (
          <div id={`${id}-problem`} className="error">
            {files.length > 0 && <p>Nothing was sent. Fix this and choose the files again:</p>}
            {problems.map((p) => (
              <p key={p}>{p}</p>
            ))}
          </div>
        )}
      </div>
      <Button type="submit" variant="secondary" className="btn-sm" busy={sending > 0}>
        {sending === 0 ? "Upload" : files.length > 1 ? `Sending ${sending} of ${files.length}…` : "Sending…"}
      </Button>
      {failed.length > 0 && (
        <Banner tone="error">
          {failed.map((f) => (
            <p key={f.name}>
              {f.name}: {f.message}
            </p>
          ))}
          Press Upload to send {failed.length === 1 ? "it" : "these"} again.
        </Banner>
      )}
    </form>
  );
}
