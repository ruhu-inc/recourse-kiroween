// Clerk sign-in / sign-up card localisation (.kiro/drafts/multilingual,
// Requirement 4.6, task 1.11). Supplies typed Clerk localization resources for
// languages Clerk supports (French, Portuguese, Arabic) and falls back
// gracefully to English (undefined) for English and unsupported languages
// (Swahili).
import type { ComponentProps } from "react";
import type { ClerkProvider } from "@clerk/react";
import type { LanguageCode } from "./languages";

export type ClerkLocalization = NonNullable<ComponentProps<typeof ClerkProvider>["localization"]>;

export const CLERK_SUPPORTED_LANGUAGES: ReadonlySet<LanguageCode> = new Set([
  "en",
  "fr",
  "pt",
  "ar",
]);

export function clerkSupportsLanguage(code: LanguageCode): boolean {
  return CLERK_SUPPORTED_LANGUAGES.has(code);
}

const RESOURCES: Partial<Record<LanguageCode, ClerkLocalization>> = {
  fr: {
    locale: "fr-FR",
    dividerText: "ou",
    formButtonPrimary: "Continuer",
    socialButtonsBlockButton: "Continuer avec {{provider|titleize}}",
    formFieldLabel__emailAddress: "Adresse e-mail",
    formFieldLabel__password: "Mot de passe",
    formFieldLabel__firstName: "Prénom",
    formFieldLabel__lastName: "Nom",
    formFieldInputPlaceholder__emailAddress: "Saisissez votre adresse e-mail",
    formFieldInputPlaceholder__password: "Saisissez votre mot de passe",
    signIn: {
      start: {
        title: "Se connecter à {{applicationName}}",
        subtitle: "Bon retour ! Connectez-vous pour continuer",
        actionText: "Vous n'avez pas de compte ?",
        actionLink: "Créer un compte",
      },
      password: {
        title: "Saisissez votre mot de passe",
        subtitle: "Saisissez le mot de passe associé à votre compte",
        actionLink: "Utiliser une autre méthode",
      },
    },
    signUp: {
      start: {
        title: "Créer votre compte",
        subtitle: "Bienvenue ! Renseignez vos informations pour commencer",
        actionText: "Vous avez déjà un compte ?",
        actionLink: "Se connecter",
      },
    },
  },
  pt: {
    locale: "pt-PT",
    dividerText: "ou",
    formButtonPrimary: "Continuar",
    socialButtonsBlockButton: "Continuar com {{provider|titleize}}",
    formFieldLabel__emailAddress: "Endereço de e-mail",
    formFieldLabel__password: "Palavra-passe",
    formFieldLabel__firstName: "Nome próprio",
    formFieldLabel__lastName: "Apelido",
    formFieldInputPlaceholder__emailAddress: "Introduza o seu endereço de e-mail",
    formFieldInputPlaceholder__password: "Introduza a sua palavra-passe",
    signIn: {
      start: {
        title: "Iniciar sessão em {{applicationName}}",
        subtitle: "Bem-vindo de volta! Inicie sessão para continuar",
        actionText: "Ainda não tem conta?",
        actionLink: "Criar conta",
      },
      password: {
        title: "Introduza a sua palavra-passe",
        subtitle: "Introduza a palavra-passe associada à sua conta",
        actionLink: "Usar outro método",
      },
    },
    signUp: {
      start: {
        title: "Criar a sua conta",
        subtitle: "Bem-vindo! Preencha os dados para começar",
        actionText: "Já tem uma conta?",
        actionLink: "Iniciar sessão",
      },
    },
  },
  ar: {
    locale: "ar-SA",
    dividerText: "أو",
    formButtonPrimary: "متابعة",
    socialButtonsBlockButton: "المتابعة باستخدام {{provider|titleize}}",
    formFieldLabel__emailAddress: "البريد الإلكتروني",
    formFieldLabel__password: "كلمة المرور",
    formFieldLabel__firstName: "الاسم الأول",
    formFieldLabel__lastName: "اسم العائلة",
    formFieldInputPlaceholder__emailAddress: "أدخل بريدك الإلكتروني",
    formFieldInputPlaceholder__password: "أدخل كلمة المرور",
    signIn: {
      start: {
        title: "تسجيل الدخول إلى {{applicationName}}",
        subtitle: "مرحبًا بعودتك! سجّل الدخول للمتابعة",
        actionText: "ليس لديك حساب؟",
        actionLink: "إنشاء حساب",
      },
      password: {
        title: "أدخل كلمة المرور",
        subtitle: "أدخل كلمة المرور المرتبطة بحسابك",
        actionLink: "استخدام طريقة أخرى",
      },
    },
    signUp: {
      start: {
        title: "إنشاء حسابك",
        subtitle: "مرحبًا بك! أكمل التفاصيل للبدء",
        actionText: "هل لديك حساب بالفعل؟",
        actionLink: "تسجيل الدخول",
      },
    },
  },
};

export function clerkLocalization(code: LanguageCode): ClerkLocalization | undefined {
  return RESOURCES[code];
}
