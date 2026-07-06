#!/bin/bash

echo "Analist ajanı için geçmiş veriler temizleniyor..."

# Durum (state) ve thread eşleştirme dosyalarını sil (config.json silinmez!)
rm -f op_poller_state.json
rm -f op_thread_mapping.json
rm -f periodic_state.json

# Tüm geçmiş diyalogları ve klonlanan çalışma alanlarını barındıran memory klasörünü sil
rm -rf memory/

echo "Temizlik tamamlandı! JSON state dosyaları ve memory klasörü sıfırlandı."
echo "Sistemi tamamen sıfırdan test edebilirsiniz."
