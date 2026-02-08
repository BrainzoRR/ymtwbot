#!/usr/bin/env python3
"""
Скрипт для получения токена Яндекс.Музыки
"""

def get_token_via_credentials():
    """Получение токена через логин и пароль"""
    try:
        from yandex_music import Client
    except ImportError:
        print("Устанавливаю yandex-music...")
        import subprocess
        subprocess.run(["pip", "install", "yandex-music", "--break-system-packages"], check=True)
        from yandex_music import Client
    
    print("=== Получение токена Яндекс.Музыки ===\n")
    print("⚠️  Внимание: твои данные не сохраняются и не передаются никуда!")
    print("Они используются только для получения токена.\n")
    
    username = input("Введи email или логин Яндекса: ").strip()
    
    import getpass
    password = getpass.getpass("Введи пароль: ")
    
    print("\n🔄 Получаю токен...")
    
    try:
        client = Client.from_credentials(username, password)
        token = client.token
        
        print("\n✅ Токен успешно получен!")
        print("\n" + "="*60)
        print("Твой токен:")
        print(token)
        print("="*60)
        print("\n📝 Сохрани этот токен в файл .env в переменную YANDEX_TOKEN")
        print("   или прямо в код бота в переменную YANDEX_TOKEN\n")
        
        # Сохранение в файл
        save = input("Сохранить токен в файл token.txt? (y/n): ").lower()
        if save == 'y':
            with open('yandex_token.txt', 'w') as f:
                f.write(token)
            print("✅ Токен сохранен в файл yandex_token.txt")
        
        return token
        
    except Exception as e:
        print(f"\n❌ Ошибка получения токена: {e}")
        print("\n💡 Возможные причины:")
        print("   - Неверный логин или пароль")
        print("   - Включена двухфакторная аутентификация")
        print("   - Нужна подписка на Яндекс.Музыку")
        print("\n💡 Попробуй альтернативный способ:")
        print("   1. Открой https://music.yandex.ru в браузере")
        print("   2. Войди в аккаунт")
        print("   3. Открой DevTools (F12)")
        print("   4. Application → Cookies → music.yandex.ru")
        print("   5. Найди cookie 'Session_id' - это твой токен")
        return None


def get_token_via_browser():
    """Инструкция по получению токена через браузер"""
    print("\n=== Получение токена через браузер ===\n")
    print("1. Открой https://music.yandex.ru в браузере")
    print("2. Войди в свой аккаунт Яндекса")
    print("3. Нажми F12 (откроются инструменты разработчика)")
    print("4. Перейди во вкладку 'Application' (или 'Хранилище')")
    print("5. Слева найди: Cookies → https://music.yandex.ru")
    print("6. Найди cookie с именем 'Session_id'")
    print("7. Скопируй значение этого cookie - это твой токен")
    print("\n📝 Сохрани токен в .env файл или прямо в код бота\n")


if __name__ == "__main__":
    print("Выбери способ получения токена:\n")
    print("1. Через логин и пароль (рекомендуется)")
    print("2. Инструкция по получению через браузер")
    print()
    
    choice = input("Твой выбор (1 или 2): ").strip()
    
    if choice == "1":
        get_token_via_credentials()
    elif choice == "2":
        get_token_via_browser()
    else:
        print("❌ Неверный выбор")
