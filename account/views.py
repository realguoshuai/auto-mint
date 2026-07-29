from rest_framework import viewsets, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.authtoken.models import Token
from django.contrib.auth.models import User
from django.contrib.auth import authenticate, login, logout
from rest_framework.serializers import ModelSerializer
import json


class UserSerializer(ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name', 'date_joined']


class UserViewSet(viewsets.ReadOnlyModelViewSet):
    """用户信息"""
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['get'])
    def me(self, request):
        """获取当前用户信息"""
        serializer = self.get_serializer(request.user)
        return Response(serializer.data)


@api_view(['POST'])
@permission_classes([AllowAny])
def user_login(request):
    """用户登录"""
    try:
        data = json.loads(request.body) if request.content_type == 'application/json' else request.data
        username = data.get('username', '')
        password = data.get('password', '')
        
        if not username or not password:
            return Response({
                'code': 400,
                'message': '用户名和密码不能为空'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # 验证用户
        user = authenticate(username=username, password=password)
        
        if user is None:
            return Response({
                'code': 401,
                'message': '用户名或密码错误'
            }, status=status.HTTP_401_UNAUTHORIZED)
        
        if not user.is_active:
            return Response({
                'code': 403,
                'message': '账户已被禁用'
            }, status=status.HTTP_403_FORBIDDEN)
        
        # 获取或创建Token
        token, created = Token.objects.get_or_create(user=user)
        
        # 执行登录
        login(request, user)
        
        return Response({
            'code': 200,
            'message': '登录成功',
            'data': {
                'token': token.key,
                'user': {
                    'id': user.id,
                    'username': user.username,
                    'email': user.email,
                    'first_name': user.first_name,
                    'last_name': user.last_name,
                    'date_joined': user.date_joined.strftime('%Y-%m-%d %H:%M:%S'),
                }
            }
        })
        
    except Exception as e:
        return Response({
            'code': 500,
            'message': f'登录失败: {str(e)}'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([AllowAny])
def user_register(request):
    """用户注册"""
    try:
        data = json.loads(request.body) if request.content_type == 'application/json' else request.data
        username = data.get('username', '')
        password = data.get('password', '')
        email = data.get('email', '')
        
        # 验证参数
        if not username or not password:
            return Response({
                'code': 400,
                'message': '用户名和密码不能为空'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        if len(username) < 3:
            return Response({
                'code': 400,
                'message': '用户名至少3个字符'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        if len(password) < 6:
            return Response({
                'code': 400,
                'message': '密码至少6个字符'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # 检查用户名是否已存在
        if User.objects.filter(username=username).exists():
            return Response({
                'code': 400,
                'message': '用户名已存在'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # 检查邮箱是否已存在
        if email and User.objects.filter(email=email).exists():
            return Response({
                'code': 400,
                'message': '邮箱已被使用'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # 创建用户
        user = User.objects.create_user(
            username=username,
            password=password,
            email=email
        )
        
        # 创建Token
        token = Token.objects.create(user=user)
        
        return Response({
            'code': 200,
            'message': '注册成功',
            'data': {
                'token': token.key,
                'user': {
                    'id': user.id,
                    'username': user.username,
                    'email': user.email,
                    'date_joined': user.date_joined.strftime('%Y-%m-%d %H:%M:%S'),
                }
            }
        })
        
    except Exception as e:
        return Response({
            'code': 500,
            'message': f'注册失败: {str(e)}'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def user_logout(request):
    """用户登出"""
    try:
        # 删除Token
        if hasattr(request.user, 'auth_token'):
            request.user.auth_token.delete()
        
        # 执行登出
        logout(request)
        
        return Response({
            'code': 200,
            'message': '登出成功'
        })
        
    except Exception as e:
        return Response({
            'code': 500,
            'message': f'登出失败: {str(e)}'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def user_info(request):
    """获取当前登录用户信息"""
    user = request.user
    return Response({
        'code': 200,
        'data': {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'date_joined': user.date_joined.strftime('%Y-%m-%d %H:%M:%S'),
            'last_login': user.last_login.strftime('%Y-%m-%d %H:%M:%S') if user.last_login else None,
        }
    })


@api_view(['PUT'])
@permission_classes([IsAuthenticated])
def user_update(request):
    """更新用户信息"""
    try:
        data = json.loads(request.body) if request.content_type == 'application/json' else request.data
        user = request.user
        
        # 更新允许的字段
        if 'email' in data:
            # 检查邮箱是否已被其他用户使用
            if User.objects.filter(email=data['email']).exclude(id=user.id).exists():
                return Response({
                    'code': 400,
                    'message': '邮箱已被使用'
                }, status=status.HTTP_400_BAD_REQUEST)
            user.email = data['email']
        
        if 'first_name' in data:
            user.first_name = data['first_name']
        
        if 'last_name' in data:
            user.last_name = data['last_name']
        
        user.save()
        
        return Response({
            'code': 200,
            'message': '更新成功',
            'data': {
                'id': user.id,
                'username': user.username,
                'email': user.email,
                'first_name': user.first_name,
                'last_name': user.last_name,
            }
        })
        
    except Exception as e:
        return Response({
            'code': 500,
            'message': f'更新失败: {str(e)}'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def change_password(request):
    """修改密码"""
    try:
        data = json.loads(request.body) if request.content_type == 'application/json' else request.data
        user = request.user
        
        old_password = data.get('old_password', '')
        new_password = data.get('new_password', '')
        
        if not old_password or not new_password:
            return Response({
                'code': 400,
                'message': '旧密码和新密码不能为空'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        if len(new_password) < 6:
            return Response({
                'code': 400,
                'message': '新密码至少6个字符'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # 验证旧密码
        if not user.check_password(old_password):
            return Response({
                'code': 400,
                'message': '旧密码错误'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # 设置新密码
        user.set_password(new_password)
        user.save()
        
        # 重新生成Token（使旧Token失效）
        if hasattr(user, 'auth_token'):
            user.auth_token.delete()
        token = Token.objects.create(user=user)
        
        return Response({
            'code': 200,
            'message': '密码修改成功',
            'data': {
                'token': token.key
            }
        })
        
    except Exception as e:
        return Response({
            'code': 500,
            'message': f'密码修改失败: {str(e)}'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
