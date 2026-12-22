import React, { useMemo, useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  FolderTree,
  FolderOpen,
  Shield,
  User as UserIcon,
  Search,
  Plus,
  UserPlus,
  Layers,
} from 'lucide-react';
import { filterTreeByQuery } from '../utils/authTreeHelpers';

export default function AuthTreeSidebar({
  tree = [],
  selection = null,
  onSelectNode,
  onSelectUser,
  onOpenCreateNode,
  onOpenCreateUser,
  canEditTree = false,
}) {
  const [searchQuery, setSearchQuery] = useState('');
  const [collapsed, setCollapsed] = useState({});

  const visibleTree = useMemo(() => filterTreeByQuery(tree, searchQuery), [tree, searchQuery]);
  const isSearching = searchQuery.trim().length > 0;

  const toggleNode = (code) => {
    setCollapsed((prev) => ({ ...prev, [code]: !prev[code] }));
  };

  const renderBranch = (node, depth = 0) => {
    const isDept = (node.node_type || '').toUpperCase() === 'DEPARTMENT';
    const hasNested = (node.children?.length || 0) > 0 || (node.members?.length || 0) > 0;
    const isOpen = isSearching ? true : !collapsed[node.role_code];
    const isSelected = selection?.type === 'node' && selection.roleCode === node.role_code;

    return (
      <div key={node.role_code} data-testid={`auth-tree-node-${node.role_code}`}>
        <div
          style={{ paddingLeft: `${depth * 14 + 8}px` }}
          className={`group flex items-center gap-1.5 rounded-lg pr-2 py-1.5 cursor-pointer transition ${
            isSelected
              ? 'bg-purple-50 text-purple-950 ring-1 ring-purple-200 font-semibold'
              : 'hover:bg-slate-50 text-slate-700'
          }`}
          onClick={() => onSelectNode(node.role_code)}
        >
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              if (hasNested) toggleNode(node.role_code);
            }}
            className={`p-0.5 rounded hover:bg-slate-200/70 text-slate-400 ${hasNested ? 'visible' : 'invisible'}`}
            aria-label={`${node.role_label} genişlet veya daralt`}
          >
            {isOpen ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
          </button>

          {isDept ? (
            <FolderOpen className={`w-4 h-4 shrink-0 ${isSelected ? 'text-purple-700' : 'text-indigo-600'}`} />
          ) : (
            <Shield className={`w-3.5 h-3.5 shrink-0 ${isSelected ? 'text-purple-700' : 'text-slate-500'}`} />
          )}

          <span className={`text-xs truncate flex-1 ${isDept ? 'font-semibold text-slate-900' : 'font-medium'}`}>
            {node.role_label}
          </span>

          <span
            className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-full shrink-0 ${
              isSelected
                ? 'bg-purple-200/70 text-purple-900'
                : 'bg-slate-100 text-slate-500'
            }`}
            title="Bu daldaki tekil kişi sayısı"
          >
            {node.total_member_count ?? (node.members?.length || 0)}
          </span>
        </div>

        {isOpen && (
          <div className="mt-0.5 space-y-0.5">
            {(node.children || []).map((child) => renderBranch(child, depth + 1))}

            {(node.members || []).map((member) => {
              const memberSelected = selection?.type === 'user' && selection.userId === member.id;
              const overrideTotal = (member.allow_override_count || 0) + (member.deny_override_count || 0) + (member.screen_override_count || 0);
              return (
                <div
                  key={`${node.role_code}-u-${member.id}`}
                  data-testid={`auth-tree-user-${node.role_code}-${member.id}`}
                  style={{ paddingLeft: `${(depth + 1) * 14 + 22}px` }}
                  onClick={() => onSelectUser(member.id)}
                  className={`flex items-center gap-1.5 rounded-lg pr-2 py-1.5 cursor-pointer transition ${
                    memberSelected
                      ? 'bg-slate-900 text-white shadow-xs'
                      : 'hover:bg-slate-50 text-slate-700'
                  }`}
                >
                  <span
                    className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                      member.is_active ? 'bg-emerald-500' : 'bg-slate-300'
                    }`}
                  />
                  <UserIcon className={`w-3.5 h-3.5 shrink-0 ${memberSelected ? 'text-purple-300' : 'text-slate-400'}`} />
                  <span className={`text-xs truncate flex-1 ${member.is_active ? '' : 'line-through opacity-60'}`} title={member.manager_name ? `Bağlı olduğu yönetici: ${member.manager_name}` : undefined}>
                    {member.full_name}
                    {member.manager_name && (
                      <span className={`ml-1 text-[10px] font-normal ${memberSelected ? 'text-slate-300' : 'text-slate-400'}`}>
                        ↳ {member.manager_name.split(' ')[0]}
                      </span>
                    )}
                  </span>

                  <div className="flex items-center gap-1 shrink-0">
                    {member.group_count > 1 && (
                      <span
                        title="Birden fazla grupta yer alıyor"
                        className={`inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded-full ${
                          memberSelected
                            ? 'bg-white/15 text-purple-100'
                            : 'bg-indigo-50 text-indigo-700'
                        }`}
                      >
                        <Layers className="w-2.5 h-2.5" />
                        {member.group_count}
                      </span>
                    )}
                    {member.allow_override_count > 0 && (
                      <span
                        title={`${member.allow_override_count} özel açık yetki`}
                        className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-full ${
                          memberSelected
                            ? 'bg-emerald-500/25 text-emerald-200'
                            : 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                        }`}
                      >
                        +{member.allow_override_count}
                      </span>
                    )}
                    {member.deny_override_count > 0 && (
                      <span
                        title={`${member.deny_override_count} özel kapalı yetki`}
                        className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-full ${
                          memberSelected
                            ? 'bg-rose-500/25 text-rose-200'
                            : 'bg-rose-50 text-rose-700 border border-rose-200'
                        }`}
                      >
                        -{member.deny_override_count}
                      </span>
                    )}
                    {overrideTotal === 0 && member.screen_override_count > 0 && (
                      <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-amber-50 text-amber-700">
                        ekran
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    );
  };

  return (
    <aside
      data-testid="auth-tree-sidebar"
      className="rounded-xl border border-slate-200 bg-white shadow-xs flex flex-col overflow-hidden"
    >
      <div className="p-3 border-b border-slate-200 bg-slate-50/70 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <FolderTree className="w-4 h-4 text-purple-700" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-800">Yetki Ağacı</h3>
          </div>
          {canEditTree && (
            <div className="flex items-center gap-1">
              <button
                type="button"
                data-testid="auth-tree-add-node-btn"
                onClick={onOpenCreateNode}
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white hover:bg-slate-100 px-2 py-1 text-[11px] font-medium text-slate-700"
                title="Yeni departman veya alt grup oluştur"
              >
                <Plus className="w-3 h-3" /> Dal / Grup
              </button>
              <button
                type="button"
                data-testid="auth-tree-add-user-btn"
                onClick={onOpenCreateUser}
                className="inline-flex items-center gap-1 rounded-md bg-slate-900 hover:bg-slate-800 px-2 py-1 text-[11px] font-medium text-white"
                title="Yeni kullanıcı ekle"
              >
                <UserPlus className="w-3 h-3" /> Kişi
              </button>
            </div>
          )}
        </div>

        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            data-testid="auth-tree-search-input"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Departman, grup veya kişi ara…"
            className="w-full rounded-lg border border-slate-200 bg-white pl-8 pr-3 py-1.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-purple-400 focus:outline-none"
          />
        </div>
      </div>

      <div className="p-2 space-y-1 max-h-[72vh] overflow-y-auto">
        {visibleTree.length === 0 ? (
          <p className="py-8 text-center text-xs text-slate-400">Eşleşen dal veya kişi bulunamadı.</p>
        ) : (
          visibleTree.map((rootNode) => renderBranch(rootNode, 0))
        )}
      </div>
    </aside>
  );
}
