/**
 * Fixed headings and labels of the home page's plain-language explanation panel, in English, Hindi and Tamil.
 *
 * The explanation text itself comes from the API's templates (`cloud/twinspotter_cloud/explain.py`); these are only
 * the panel's own section headings and badge labels, so that a Hindi or Tamil explanation is not framed by English
 * headings. Any other language (machine translated through Sarvam) keeps the English headings and its
 * "Machine translated" label.
 *
 * Every Hindi and Tamil string here awaits a check by a native speaker (see `cloud/README.md`, "Explanation panel
 * headings"). They were written without any native-speaker review.
 */
import type { IncidentKind, Severity } from "@/lib/api"

export const LABEL_LANGS = ["en", "hi", "ta"] as const
export type LabelLang = (typeof LABEL_LANGS)[number]

export const LABEL_KEYS = [
  "what_happened",
  "what_it_means",
  "what_to_do",
  "urgency",
  "evidence",
  "check_notes",
  "fields_used",
  "kind.alarm",
  "kind.warning",
  "kind.notice",
  "kind.info",
  "severity.critical",
  "severity.warning",
  "severity.info",
] as const
export type LabelKey = (typeof LABEL_KEYS)[number]

export const EXPLAIN_LABELS: Record<LabelLang, Record<LabelKey, string>> = {
  en: {
    what_happened: "What happened",
    what_it_means: "What it means",
    what_to_do: "What to do",
    urgency: "How urgent",
    evidence: "Evidence",
    check_notes: "About these checks",
    fields_used: "Fields used:",
    "kind.alarm": "Alarm",
    "kind.warning": "Warning",
    "kind.notice": "To confirm",
    "kind.info": "Info",
    "severity.critical": "Critical",
    "severity.warning": "Warning",
    "severity.info": "Info",
  },
  hi: {
    what_happened: "क्या हुआ",
    what_it_means: "इसका क्या मतलब है",
    what_to_do: "क्या करें",
    urgency: "कितना ज़रूरी",
    evidence: "सबूत",
    check_notes: "इन जाँचों के बारे में",
    fields_used: "इस्तेमाल किए गए फ़ील्ड:",
    "kind.alarm": "अलार्म",
    "kind.warning": "चेतावनी",
    "kind.notice": "पुष्टि करें",
    "kind.info": "जानकारी",
    "severity.critical": "गंभीर",
    "severity.warning": "चेतावनी",
    "severity.info": "जानकारी",
  },
  ta: {
    what_happened: "என்ன நடந்தது",
    what_it_means: "இதன் பொருள்",
    what_to_do: "என்ன செய்ய வேண்டும்",
    urgency: "எவ்வளவு அவசரம்",
    evidence: "ஆதாரம்",
    check_notes: "இந்தச் சரிபார்ப்புகள் பற்றி",
    fields_used: "பயன்படுத்திய புலங்கள்:",
    "kind.alarm": "அபாய எச்சரிக்கை",
    "kind.warning": "எச்சரிக்கை",
    "kind.notice": "உறுதிசெய்யவும்",
    "kind.info": "தகவல்",
    "severity.critical": "தீவிரம்",
    "severity.warning": "எச்சரிக்கை",
    "severity.info": "தகவல்",
  },
}

/** The language the panel's headings are shown in: the explanation's own language for en, hi and ta (template
 * languages), English for any other (machine translated) language. */
export function labelLang(lang: string | null | undefined): LabelLang {
  return (LABEL_LANGS as readonly string[]).includes(lang ?? "") ? (lang as LabelLang) : "en"
}

/** Headings and labels for an explanation in `lang`, with the language they are written in (for the `lang`
 * attribute, so the browser picks the Devanagari or Tamil font). */
export function explainLabels(lang: string | null | undefined): { lang: LabelLang; t: Record<LabelKey, string> } {
  const l = labelLang(lang)
  return { lang: l, t: EXPLAIN_LABELS[l] }
}

export const kindLabelKey = (kind: IncidentKind): LabelKey => `kind.${kind}`
export const severityLabelKey = (severity: Severity): LabelKey => `severity.${severity}`
