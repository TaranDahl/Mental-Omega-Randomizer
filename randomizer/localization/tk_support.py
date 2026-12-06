"""Tk-level display translation hooks.

The launcher stores English identifiers everywhere (mission codes, unit IDs,
reward names, option values, INI tokens).  Rather than rewriting every widget
call site, this module patches the Tk display surfaces once: widget text,
dialog titles, notebook tabs, menu labels, tree cells, combobox labels and
tooltip labels.  Persisted values stay English while players see Chinese.
"""

import functools
import tkinter as tk
from tkinter import messagebox, ttk

from . import (
    configure_tk_defaults,
    language_is_chinese,
    tr,
    tr_block,
)

_TEXT_KEYS = ('text', 'label', 'title')
_PATCHED = False


def _is_string(value):
    return isinstance(value, str)


def _translate_known(mapping, keys=_TEXT_KEYS):
    for key in keys:
        if key in mapping and _is_string(mapping[key]):
            mapping[key] = tr_block(mapping[key])


def _merge_cnf(cnf, kw):
    """Normalize the legacy ``cnf`` dict argument of classic Tk widgets."""
    merged = dict(cnf) if isinstance(cnf, dict) else {}
    merged.update(kw)
    return merged


def _variable_for(master):
    try:
        return tk.StringVar(master=master)
    except (tk.TclError, RuntimeError):
        return tk.StringVar()


class _LabelProxy:
    """Keep one label's textvariable synchronized with a translated copy."""

    def __init__(self, variable, master):
        self.variable = variable
        self.proxy = _variable_for(master)
        variable.trace_add('write', self._sync)

    def _sync(self, *_args):
        try:
            value = self.variable.get()
        except (tk.TclError, ValueError):
            value = ''
        if not _is_string(value):
            value = str(value)
        self.proxy.set(tr_block(value))

    def start(self):
        self._sync()


def _label_init_factory(original, ttk_style):
    if ttk_style:
        @functools.wraps(original)
        def wrapper(self, master=None, **kw):
            kw = dict(kw)
            variable = kw.get('textvariable')
            if isinstance(variable, tk.Variable):
                proxy = _LabelProxy(variable, master)
                kw['textvariable'] = proxy.proxy
                original(self, master, **kw)
                proxy.start()
                return
            _translate_known(kw)
            original(self, master, **kw)
        return wrapper

    @functools.wraps(original)
    def wrapper(self, master=None, cnf=None, **kw):
        merged = _merge_cnf(cnf, kw)
        variable = merged.get('textvariable')
        if isinstance(variable, tk.Variable):
            proxy = _LabelProxy(variable, master)
            merged['textvariable'] = proxy.proxy
            original(self, master, merged)
            proxy.start()
            return
        _translate_known(merged)
        original(self, master, merged)
    return wrapper


def _sample_init_factory(original, ttk_style):
    if ttk_style:
        @functools.wraps(original)
        def wrapper(self, master=None, **kw):
            kw = dict(kw)
            _translate_known(kw)
            original(self, master, **kw)
        return wrapper

    @functools.wraps(original)
    def wrapper(self, master=None, cnf=None, **kw):
        merged = _merge_cnf(cnf, kw)
        _translate_known(merged)
        original(self, master, merged)
    return wrapper


def _configure_factory(original):
    @functools.wraps(original)
    def wrapper(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            cnf = dict(cnf)
            _translate_known(cnf)
            original(self, cnf, **kw)
            return
        _translate_known(kw)
        return original(self, cnf, **kw)
    return wrapper


def _label_configure_factory(original):
    """Keep a translated proxy when a label switches its textvariable."""
    @functools.wraps(original)
    def wrapper(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            cnf = dict(cnf)
            variable = cnf.get('textvariable')
            if isinstance(variable, tk.Variable):
                proxy = _LabelProxy(variable, self)
                cnf['textvariable'] = proxy.proxy
                result = original(self, cnf, **kw)
                proxy.start()
                self._i18n_label_proxy = proxy
                return result
            _translate_known(cnf)
            original(self, cnf, **kw)
            return
        variable = kw.get('textvariable')
        if isinstance(variable, tk.Variable):
            proxy = _LabelProxy(variable, self)
            kw['textvariable'] = proxy.proxy
            result = original(self, kw)
            proxy.start()
            self._i18n_label_proxy = proxy
            return result
        _translate_known(kw)
        return original(self, cnf, **kw)
    return wrapper


def _patch_class(cls, label=False, ttk_style=True):
    original_init = cls.__init__
    cls.__init__ = (
        _label_init_factory(original_init, ttk_style)
        if label else _sample_init_factory(original_init, ttk_style)
    )
    cls.configure = (
        _label_configure_factory(cls.configure)
        if label else _configure_factory(cls.configure)
    )
    cls.config = cls.configure


def _translate_cell_value(value):
    if isinstance(value, str):
        return tr_block(value)
    return value


class LocalizedTreeview(ttk.Treeview):
    """Treeview that displays translated cells but returns stored values."""

    def __init__(self, master=None, **kw):
        self._i18n_originals = {}
        super().__init__(master, **kw)

    def heading(self, column, option=None, **kw):
        if option is not None and not kw:
            return super().heading(column, option)
        kw = dict(kw)
        _translate_known(kw)
        return super().heading(column, option, **kw)

    def insert(self, parent, index, iid=None, **kw):
        kw = dict(kw)
        values = kw.get('values')
        originals = None
        if values is not None:
            originals = list(values)
            kw['values'] = [_translate_cell_value(value) for value in values]
        if iid is None:
            new_iid = super().insert(parent, index, **kw)
        else:
            new_iid = super().insert(parent, index, iid, **kw)
        if originals is not None:
            self._i18n_originals[new_iid] = originals
        return new_iid

    def item(self, item, option=None, **kw):
        kw = dict(kw)
        if 'values' in kw:
            originals = list(kw['values'])
            kw['values'] = [
                _translate_cell_value(value) for value in originals
            ]
            result = super().item(item, option, **kw)
            self._i18n_originals[item] = originals
            return result
        result = super().item(item, option, **kw)
        if option == 'values':
            return tuple(self._i18n_originals.get(item, result))
        if option is None and isinstance(result, dict) and 'values' in result:
            result = dict(result)
            result['values'] = tuple(
                self._i18n_originals.get(item, result['values'])
            )
        return result

    def delete(self, *items):
        for item in items:
            self._i18n_originals.pop(item, None)
        return super().delete(*items)

    def _column_index(self, column):
        columns = list(self['columns'])
        if isinstance(column, str) and column in columns:
            return columns.index(column)
        if isinstance(column, int):
            return column
        return None

    def set(self, item, column=None, value=None):
        originals = self._i18n_originals.get(item)
        if value is not None:
            index = self._column_index(column)
            if originals is not None and index is not None and index < len(originals):
                originals[index] = value
            return super().set(item, column, _translate_cell_value(value))
        if column is None:
            displayed = super().set(item)
            if originals is None:
                return displayed
            columns = list(self['columns'])
            return {
                name: originals[index]
                if index < len(originals) else displayed.get(name)
                for index, name in enumerate(columns)
            }
        index = self._column_index(column)
        if originals is not None and index is not None and index < len(originals):
            return originals[index]
        return super().set(item, column)


class LocalizedCombobox(ttk.Combobox):
    """Combobox showing translated labels while storing English values."""

    def __init__(self, master=None, **kw):
        kw = dict(kw)
        self._i18n_display_to_value = {}
        self._i18n_labels = []
        self._i18n_raw_values = ()
        self._i18n_value_var = kw.pop('textvariable', None)
        if self._i18n_value_var is None:
            self._i18n_value_var = _variable_for(master)
        self._i18n_display_var = _variable_for(master)
        values = kw.pop('values', None)
        self._i18n_apply_values(values)
        kw['textvariable'] = self._i18n_display_var
        super().__init__(master, **kw)
        self._i18n_value_var.trace_add('write', self._i18n_on_value_write)
        self.bind('<<ComboboxSelected>>', self._i18n_on_select, add='+')
        self._i18n_sync_display()

    def _i18n_apply_values(self, values):
        values = tuple(values or ())
        self._i18n_raw_values = values
        self._i18n_display_to_value = {}
        labels = []
        for value in values:
            label = tr(str(value)) if _is_string(value) else str(value)
            labels.append(label)
            self._i18n_display_to_value.setdefault(label, value)
        self._i18n_labels = labels

    def _i18n_label_for(self, value):
        if _is_string(value):
            return tr(value)
        return str(value) if value is not None else ''

    def _i18n_sync_display(self):
        try:
            value = self._i18n_value_var.get()
        except (tk.TclError, ValueError):
            value = ''
        self._i18n_display_var.set(self._i18n_label_for(value))

    def _i18n_on_value_write(self, *_args):
        self._i18n_sync_display()

    def _i18n_on_select(self, _event=None):
        label = self._i18n_display_var.get()
        value = self._i18n_display_to_value.get(label, label)
        self._i18n_value_var.set(value)
        self._i18n_sync_display()

    def _i18n_refresh_values(self):
        try:
            super().configure(values=tuple(self._i18n_labels))
        except tk.TclError:
            pass

    def get(self):
        try:
            return self._i18n_value_var.get()
        except (tk.TclError, ValueError):
            return ''

    def set(self, value):
        original = self._i18n_display_to_value.get(value, value)
        self._i18n_value_var.set(original)
        self._i18n_sync_display()

    def current(self, newindex=None):
        if newindex is None:
            try:
                return self._i18n_labels.index(self._i18n_display_var.get())
            except ValueError:
                return -1
        if isinstance(newindex, int) and 0 <= newindex < len(self._i18n_raw_values):
            self.set(self._i18n_raw_values[newindex])
            return super().current()
        return super().current(newindex)

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            cnf = dict(cnf)
            if 'values' in cnf:
                self._i18n_apply_values(cnf.pop('values'))
                cnf['values'] = tuple(self._i18n_labels)
            cnf.pop('textvariable', None)
            result = super().configure(cnf, **kw)
            if 'values' in kw:
                self._i18n_apply_values(kw.pop('values'))
                kw['values'] = tuple(self._i18n_labels)
                result = super().configure(None, **kw)
            return result
        if 'values' in kw:
            self._i18n_apply_values(kw.pop('values'))
            kw['values'] = tuple(self._i18n_labels)
        if 'textvariable' in kw:
            kw.pop('textvariable')
        return super().configure(cnf, **kw)

    config = configure

    def cget(self, key):
        if key == 'values':
            return tuple(self._i18n_raw_values)
        if key == 'textvariable':
            return self._i18n_value_var
        return super().cget(key)

    def __setitem__(self, key, value):
        if key == 'values':
            self.configure(values=value)
            return
        super().__setitem__(key, value)


def _install_widgets():
    ttk_labels = (
        (ttk.Label, True),
        (ttk.Button, False),
        (ttk.Checkbutton, False),
        (ttk.Radiobutton, False),
        (ttk.LabelFrame, False),
        (ttk.Menubutton, False),
        (ttk.Notebook, False),
    )
    for cls, label in ttk_labels:
        _patch_class(cls, label=label, ttk_style=True)
    tk_labels = (
        (tk.Label, True),
        (tk.Button, False),
        (tk.Checkbutton, False),
        (tk.Radiobutton, False),
        (tk.LabelFrame, False),
        (tk.Message, False),
    )
    for cls, label in tk_labels:
        _patch_class(cls, label=label, ttk_style=False)
    ttk.Treeview = LocalizedTreeview
    if getattr(ttk, 'Combobox', None) is not None:
        ttk.Combobox = LocalizedCombobox
    _patch_menu()
    _patch_wm()
    _patch_notebook()
    _patch_canvas()
    _patch_text()
    _patch_dialogs()


def _patch_menu():
    for name in (
        'add_command', 'add_cascade', 'add_checkbutton', 'add_radiobutton',
    ):
        original = getattr(tk.Menu, name)

        @functools.wraps(original)
        def wrapper(self, *args, __original=original, **kw):
            kw = dict(kw)
            if 'label' in kw and _is_string(kw['label']):
                kw['label'] = tr_block(kw['label'])
            return __original(self, *args, **kw)

        setattr(tk.Menu, name, wrapper)
    original_entry = tk.Menu.entryconfigure

    @functools.wraps(original_entry)
    def entryconfigure(self, index, cnf=None, **kw):
        if isinstance(cnf, dict):
            cnf = dict(cnf)
            if 'label' in cnf and _is_string(cnf['label']):
                cnf['label'] = tr_block(cnf['label'])
        if 'label' in kw and _is_string(kw['label']):
            kw['label'] = tr_block(kw['label'])
        return original_entry(self, index, cnf, **kw)

    tk.Menu.entryconfigure = entryconfigure
    tk.Menu.entryconfig = entryconfigure


def _patch_wm():
    original_title = tk.Wm.title

    @functools.wraps(original_title)
    def title(self, string=None):
        if _is_string(string):
            string = tr_block(string)
        return original_title(self, string)

    tk.Wm.title = title


def _patch_notebook():
    original_add = ttk.Notebook.add
    original_insert = ttk.Notebook.insert
    original_tab = ttk.Notebook.tab

    @functools.wraps(original_add)
    def add(self, child, **kw):
        kw = dict(kw)
        _translate_known(kw, ('text', 'label'))
        return original_add(self, child, **kw)

    @functools.wraps(original_insert)
    def insert(self, pos, child, **kw):
        kw = dict(kw)
        _translate_known(kw, ('text', 'label'))
        return original_insert(self, pos, child, **kw)

    @functools.wraps(original_tab)
    def tab(self, tab_id, option=None, **kw):
        if option == 'text' and not kw:
            return original_tab(self, tab_id, option)
        kw = dict(kw)
        _translate_known(kw, ('text', 'label'))
        return original_tab(self, tab_id, option, **kw)

    ttk.Notebook.add = add
    ttk.Notebook.insert = insert
    ttk.Notebook.tab = tab


def _patch_canvas():
    original_create_text = tk.Canvas.create_text
    original_itemconfigure = tk.Canvas.itemconfigure

    @functools.wraps(original_create_text)
    def create_text(self, *args, **kw):
        kw = dict(kw)
        _translate_known(kw)
        return original_create_text(self, *args, **kw)

    @functools.wraps(original_itemconfigure)
    def itemconfigure(self, tagOrId, cnf=None, **kw):
        if isinstance(cnf, dict):
            cnf = dict(cnf)
            _translate_known(cnf)
        if 'text' in kw and _is_string(kw['text']):
            kw['text'] = tr_block(kw['text'])
        return original_itemconfigure(self, tagOrId, cnf, **kw)

    tk.Canvas.create_text = create_text
    tk.Canvas.itemconfigure = itemconfigure
    tk.Canvas.itemconfig = itemconfigure


def _patch_text():
    original_insert = tk.Text.insert

    @functools.wraps(original_insert)
    def insert(self, index, chars, *args):
        if _is_string(chars):
            chars = tr_block(chars)
        return original_insert(self, index, chars, *args)

    tk.Text.insert = insert


def _patch_dialogs():
    for name in (
        'showinfo', 'showerror', 'showwarning',
        'askyesno', 'askokcancel', 'askquestion', 'askretrycancel',
    ):
        original = getattr(messagebox, name, None)
        if original is None:
            continue

        @functools.wraps(original)
        def wrapper(title=None, message=None, __original=original, **options):
            if _is_string(title):
                title = tr_block(title)
            if _is_string(message):
                message = tr_block(message)
            return __original(title, message, **options)

        setattr(messagebox, name, wrapper)


def install():
    """Patch Tk display surfaces for Chinese text (idempotent)."""
    global _PATCHED
    if _PATCHED or not language_is_chinese():
        return
    configure_tk_defaults()
    _install_widgets()
    _PATCHED = True


__all__ = ['install', 'LocalizedTreeview', 'LocalizedCombobox']
