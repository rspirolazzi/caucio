import { hasMessage, t } from "@/i18n";

export class ApiError extends Error {
  constructor(
    /** 0 when there was no answer. */
    readonly status: number,
    readonly code: string,
    /** To find the request in the logs. */
    readonly reference: string | null = null,
  ) {
    super(code);
    this.name = "ApiError";
  }
}

/** Never the text of the API: it is in English and it is for who runs the platform. */
export function errorText(error: ApiError): string {
  const key = `error.${error.code}`;
  return hasMessage(key) ? t(key) : t("error.unknown");
}
