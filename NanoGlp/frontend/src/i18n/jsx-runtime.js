import * as ReactJSXRuntime from 'react/jsx-runtime';
import { getActiveLang, translateText } from './translations';

const SKIP_TAGS = new Set(['script', 'style', 'code', 'pre', 'svg', 'path']);
const TRANSLATABLE_ATTRS = [
  'placeholder',
  'title',
  'aria-label',
  'label',
  'subtitle',
  'alt',
  'description',
  'hint',
  'emptyText',
  'helperText',
  'badge',
  'caption',
];

function isPrimitiveTextPart(c) {
  return typeof c === 'string' || typeof c === 'number';
}

function translateChildren(children) {
  if (typeof children === 'string') {
    return translateText(children, 'en');
  }
  if (!Array.isArray(children)) {
    return children;
  }

  let changed = false;
  const out = [];
  let i = 0;

  while (i < children.length) {
    const item = children[i];
    if (isPrimitiveTextPart(item)) {
      let j = i;
      let hasNonEmptyString = false;
      const parts = [];
      while (j < children.length && isPrimitiveTextPart(children[j])) {
        const part = children[j];
        if (typeof part === 'string' && part.trim().length > 0) {
          hasNonEmptyString = true;
        }
        parts.push(part);
        j += 1;
      }
      if (hasNonEmptyString) {
        const joined = parts.join('');
        const translated = translateText(joined, 'en');
        if (translated !== joined) {
          out.push(translated);
          changed = true;
        } else {
          for (const p of parts) out.push(p);
        }
      } else {
        for (const p of parts) out.push(p);
      }
      i = j;
    } else if (Array.isArray(item)) {
      const nested = translateChildren(item);
      if (nested !== item) changed = true;
      out.push(nested);
      i += 1;
    } else {
      out.push(item);
      i += 1;
    }
  }

  return changed ? out : children;
}

export const Fragment = ReactJSXRuntime.Fragment;

export function translatePropsIfNeeded(type, props) {
  if (!props || getActiveLang() !== 'en') return props;
  if (props['data-no-i18n'] === 'true') return props;
  if (typeof type === 'string' && SKIP_TAGS.has(type)) return props;

  let nextProps = null;
  const ensureCopy = () => {
    if (!nextProps) nextProps = { ...props };
    return nextProps;
  };

  if ((typeof type === 'string' || type === Fragment) && props.children !== undefined) {
    const translatedChildren = translateChildren(props.children);
    if (translatedChildren !== props.children) {
      ensureCopy().children = translatedChildren;
    }
  }

  for (const attr of TRANSLATABLE_ATTRS) {
    if (typeof props[attr] === 'string' && props[attr].trim().length > 0) {
      const translatedAttr = translateText(props[attr], 'en');
      if (translatedAttr !== props[attr]) {
        ensureCopy()[attr] = translatedAttr;
      }
    }
  }

  if (
    type === 'input' &&
    (props.type === 'button' || props.type === 'submit' || props.type === 'reset') &&
    typeof props.value === 'string' &&
    props.value.trim().length > 0
  ) {
    const translatedVal = translateText(props.value, 'en');
    if (translatedVal !== props.value) {
      ensureCopy().value = translatedVal;
    }
  }

  return nextProps || props;
}

export function jsx(type, props, key) {
  return ReactJSXRuntime.jsx(type, translatePropsIfNeeded(type, props), key);
}

export function jsxs(type, props, key) {
  return ReactJSXRuntime.jsxs(type, translatePropsIfNeeded(type, props), key);
}
