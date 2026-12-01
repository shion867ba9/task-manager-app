// 追加モーダルの中でプロジェクト・テーマをその場で作る。番号は次の番号を提案し、書き換えられる
$(document).on('click', '.quick-create', function() {
  const kind = $(this).data('kind');
  const label = kind === 'project' ? 'プロジェクト' : 'テーマ';
  const projectId = $('#add_project_id').val();
  const name = window.prompt(`新しい${label}の名称`);
  if (!name || !name.trim()) return;
  $.getJSON('/api/next_code', { kind: kind }).done(function(suggest) {
    const code = window.prompt(`番号（提案: ${suggest.code}。書き換え可、空欄なら番号なし）`, suggest.code);
    if (code === null) return;
    const data = { name: name.trim(), code: code.trim() };
    if (kind === 'theme' && projectId) data.project_id = projectId;
    $.post(`/api/${kind}/quick`, data).done(function(created) {
      const option = $('<option>').val(created.id).text(created.display_name);
      if (kind === 'theme') option.attr('data-project', created.project_id || '');
      $(`#add_${kind}_id`).append(option).val(String(created.id));
      if (kind === 'project') $('#add_project_id').trigger('change');
      $(document).trigger('quick-created', [kind, created]);
    }).fail(function() { alert(`${label}を作れませんでした`); });
  });
});
