import asyncio
import os
from typing import Dict, Set, Optional
from datetime import datetime, timedelta
from collections import defaultdict

try:
    from twitchio.ext import commands
    from yandex_music import Client
except ImportError:
    print("Устанавливаю необходимые библиотеки...")
    import subprocess
    subprocess.run(["pip", "install", "twitchio", "yandex-music", "--break-system-packages"], check=True)
    from twitchio.ext import commands
    from yandex_music import Client


class MusicVote:
    """Класс для управления голосованием"""
    def __init__(self, track_info: str, requested_by: str, vote_type: str = "track"):
        self.track_info = track_info
        self.requested_by = requested_by
        self.vote_type = vote_type  # "track" или "skip"
        self.yes_votes: Set[str] = set()
        self.no_votes: Set[str] = set()
        self.started_at = datetime.now()
        self.duration = 60  # секунды
        
    def add_vote(self, user: str, vote: bool) -> bool:
        """Добавить голос. Возвращает True если голос учтен"""
        user_lower = user.lower()
        
        # Удаляем из противоположного списка если был там
        if vote:
            self.no_votes.discard(user_lower)
            if user_lower in self.yes_votes:
                return False
            self.yes_votes.add(user_lower)
        else:
            self.yes_votes.discard(user_lower)
            if user_lower in self.no_votes:
                return False
            self.no_votes.add(user_lower)
        return True
    
    def get_result(self) -> tuple[int, int]:
        """Возвращает (да, нет)"""
        return len(self.yes_votes), len(self.no_votes)
    
    def is_expired(self) -> bool:
        """Проверка истечения времени голосования"""
        return datetime.now() > self.started_at + timedelta(seconds=self.duration)


class TwitchMusicBot(commands.Bot):
    def __init__(self, token: str, channel: str, yandex_token: str):
        super().__init__(
            token=token,
            prefix='!',
            initial_channels=[channel]
        )
        
        self.channel_name = channel
        self.yandex_token = yandex_token
        self.yandex_client: Optional[Client] = None
        self.current_vote: Optional[MusicVote] = None
        self.skip_votes: Set[str] = set()
        self.skip_threshold = 5  # Количество голосов для скипа
        self.last_skip_reset = datetime.now()
        
        # Кулдауны для команд (в секундах)
        self.cooldowns: Dict[str, datetime] = defaultdict(lambda: datetime.now() - timedelta(hours=1))
        
    async def event_ready(self):
        """Вызывается когда бот подключился к Twitch"""
        print(f'✅ Бот подключен к каналу: {self.channel_name}')
        print(f'🤖 Бот запущен как: {self.nick}')
        
        # Подключение к Яндекс.Музыке
        try:
            self.yandex_client = Client(self.yandex_token).init()
            print('🎵 Подключено к Яндекс.Музыке')
        except Exception as e:
            print(f'❌ Ошибка подключения к Яндекс.Музыке: {e}')
            print('⚠️  Бот будет работать без функций управления музыкой')
        
        # Запуск проверки голосований
        asyncio.create_task(self.check_votes())
        asyncio.create_task(self.reset_skip_votes())
    
    async def event_message(self, message):
        """Обработка всех сообщений"""
        if message.echo:
            return
        
        # Обработка команд
        await self.handle_commands(message)
    
    def is_mod_or_vip(self, ctx) -> bool:
        """Проверка является ли пользователь модератором, VIP или стримером"""
        if ctx.author.is_mod or ctx.author.is_broadcaster:
            return True
        if ctx.author.badges:
            return 'vip' in [badge.name for badge in ctx.author.badges]
        return False
    
    def check_cooldown(self, user: str, command: str, cooldown_seconds: int = 30) -> bool:
        """Проверка кулдауна команды для пользователя"""
        key = f"{user}:{command}"
        now = datetime.now()
        if now < self.cooldowns[key] + timedelta(seconds=cooldown_seconds):
            return False
        self.cooldowns[key] = now
        return True
    
    async def reset_skip_votes(self):
        """Сброс голосов за скип каждые 5 минут"""
        while True:
            await asyncio.sleep(300)  # 5 минут
            self.skip_votes.clear()
            self.last_skip_reset = datetime.now()
    
    async def check_votes(self):
        """Периодическая проверка активных голосований"""
        while True:
            await asyncio.sleep(5)
            
            if self.current_vote and self.current_vote.is_expired():
                await self.end_vote()
    
    async def end_vote(self):
        """Завершение текущего голосования"""
        if not self.current_vote:
            return
        
        vote = self.current_vote
        yes, no = vote.get_result()
        channel = self.get_channel(self.channel_name)
        
        if vote.vote_type == "track":
            if yes > no:
                await channel.send(
                    f'✅ Голосование завершено! ЗА: {yes}, ПРОТИВ: {no}. '
                    f'Трек "{vote.track_info}" будет добавлен! 🎵'
                )
                # Здесь добавить логику добавления трека в очередь
                await self.play_track_info(vote.track_info)
            else:
                await channel.send(
                    f'❌ Голосование завершено! ЗА: {yes}, ПРОТИВ: {no}. '
                    f'Трек отклонен.'
                )
        elif vote.vote_type == "skip":
            if yes > no:
                await channel.send(
                    f'⏭️ Голосование за скип завершено! ЗА: {yes}, ПРОТИВ: {no}. '
                    f'Скипаем трек!'
                )
                await self.skip_track()
            else:
                await channel.send(
                    f'❌ Голосование за скип провалено! ЗА: {yes}, ПРОТИВ: {no}.'
                )
        
        self.current_vote = None
    
    async def play_track_info(self, track_query: str):
        """Поиск и воспроизведение трека"""
        if not self.yandex_client:
            return
        
        try:
            # Поиск трека
            search_result = self.yandex_client.search(track_query, type_='track')
            
            if search_result.tracks and search_result.tracks.results:
                track = search_result.tracks.results[0]
                # Здесь нужна логика добавления в очередь или воспроизведения
                # Это зависит от того, как у вас настроен плеер
                print(f"Найден трек: {track.title} - {track.artists[0].name}")
        except Exception as e:
            print(f"Ошибка поиска трека: {e}")
    
    async def skip_track(self):
        """Пропуск текущего трека"""
        if not self.yandex_client:
            return
        
        try:
            # Здесь логика скипа трека
            # Зависит от реализации плеера
            print("Трек пропущен")
        except Exception as e:
            print(f"Ошибка скипа трека: {e}")
    
    @commands.command(name='track')
    async def request_track(self, ctx: commands.Context):
        """Запрос трека (только для модов и VIP)"""
        if not self.is_mod_or_vip(ctx):
            return
        
        if self.current_vote:
            await ctx.send(f'⚠️ @{ctx.author.name}, сейчас идет другое голосование!')
            return
        
        # Получаем название трека из сообщения
        track_query = ctx.message.content.split(' ', 1)
        if len(track_query) < 2:
            await ctx.send(f'❌ @{ctx.author.name}, укажи название трека! Пример: !track Metallica - Nothing Else Matters')
            return
        
        track_name = track_query[1]
        
        # Создаем голосование
        self.current_vote = MusicVote(track_name, ctx.author.name, "track")
        
        await ctx.send(
            f'🎵 @{ctx.author.name} предлагает трек: "{track_name}". '
            f'Голосуйте !yes или !no (60 сек)'
        )
    
    @commands.command(name='voteskip')
    async def vote_skip_track(self, ctx: commands.Context):
        """Голосование за пропуск текущего трека"""
        user = ctx.author.name.lower()
        
        if user in self.skip_votes:
            await ctx.send(f'⚠️ @{ctx.author.name}, ты уже проголосовал за скип!')
            return
        
        self.skip_votes.add(user)
        votes_needed = self.skip_threshold - len(self.skip_votes)
        
        if len(self.skip_votes) >= self.skip_threshold:
            await ctx.send(f'⏭️ Набрано {self.skip_threshold} голосов! Скипаем трек!')
            await self.skip_track()
            self.skip_votes.clear()
        else:
            await ctx.send(
                f'⏭️ Голос за скип учтен! {len(self.skip_votes)}/{self.skip_threshold} '
                f'(нужно еще {votes_needed})'
            )
    
    @commands.command(name='yes')
    async def vote_yes(self, ctx: commands.Context):
        """Голосование ЗА"""
        if not self.current_vote:
            return
        
        if self.current_vote.add_vote(ctx.author.name, True):
            yes, no = self.current_vote.get_result()
            await ctx.send(f'✅ @{ctx.author.name} голосует ЗА! Текущий счет: ЗА {yes} - ПРОТИВ {no}')
    
    @commands.command(name='no')
    async def vote_no(self, ctx: commands.Context):
        """Голосование ПРОТИВ"""
        if not self.current_vote:
            return
        
        if self.current_vote.add_vote(ctx.author.name, False):
            yes, no = self.current_vote.get_result()
            await ctx.send(f'❌ @{ctx.author.name} голосует ПРОТИВ! Текущий счет: ЗА {yes} - ПРОТИВ {no}')
    
    @commands.command(name='skip')
    async def force_skip(self, ctx: commands.Context):
        """Принудительный скип (только для модов)"""
        if not self.is_mod_or_vip(ctx):
            return
        
        await ctx.send(f'⏭️ @{ctx.author.name} скипнул трек!')
        await self.skip_track()
        self.skip_votes.clear()
    
    @commands.command(name='current')
    async def current_track(self, ctx: commands.Context):
        """Показать текущий трек"""
        if not self.yandex_client:
            await ctx.send('❌ Яндекс.Музыка не подключена')
            return
        
        try:
            # Получение информации о текущем треке
            # Здесь нужна реализация в зависимости от вашего плеера
            await ctx.send('🎵 Сейчас играет: [информация о треке]')
        except Exception as e:
            await ctx.send(f'❌ Ошибка получения информации о треке')
    
    @commands.command(name='musichelp')
    async def music_help(self, ctx: commands.Context):
        """Справка по командам бота"""
        help_text = (
            '🎵 Команды музыкального бота: '
            '!track [название] (мод/VIP) - предложить трек | '
            '!yes / !no - голосовать | '
            '!voteskip - голосовать за скип | '
            '!skip (мод) - скипнуть | '
            '!current - текущий трек'
        )
        await ctx.send(help_text)


if __name__ == '__main__':
    # Загрузка настроек из переменных окружения или конфига
    TWITCH_TOKEN = os.getenv('TWITCH_TOKEN', 'your_twitch_oauth_token')
    CHANNEL_NAME = os.getenv('CHANNEL_NAME', 'your_channel_name')
    YANDEX_TOKEN = os.getenv('YANDEX_TOKEN', 'your_yandex_token')
    
    if TWITCH_TOKEN == 'your_twitch_oauth_token':
        print('⚠️  Укажи TWITCH_TOKEN в переменных окружения или в коде!')
        print('Получить токен: https://twitchtokengenerator.com/')
        exit(1)
    
    if YANDEX_TOKEN == 'your_yandex_token':
        print('⚠️  Укажи YANDEX_TOKEN в переменных окружения или в коде!')
        exit(1)
    
    bot = TwitchMusicBot(
        token=TWITCH_TOKEN,
        channel=CHANNEL_NAME,
        yandex_token=YANDEX_TOKEN
    )
    
    bot.run()
