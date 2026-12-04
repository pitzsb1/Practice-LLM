from dotenv import load_dotenv
import os

load_dotenv()
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')

# 임베딩 모델 선언하기
from langchain_openai import OpenAIEmbeddings
embedding = OpenAIEmbeddings(model='text-embedding-3-large',  api_key=OPENAI_API_KEY)

# 언어 모델 불러오기
from langchain_ollama import ChatOllama
llm = ChatOllama(model="deepseek-r1:8b")

# Load Chroma store
from langchain_chroma import Chroma
print("Loading existing Chroma store")
persist_directory = "/Users/pitzsb1/llm-programming/chroma_store"

vectorstore = Chroma(
    persist_directory=persist_directory, 
    embedding_function=embedding
)

# Create retriever
retriever = vectorstore.as_retriever(search_kwargs={"k": 3})

# Create document chain
from langchain_classic.chains.combine_documents import create_stuff_documents_chain
from langchain_classic.chains import create_retrieval_chain
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.output_parsers import StrOutputParser # 문자열 출력 파서를 불러옵니다.

question_answering_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "사용자의 질문에 대해 아래 context에 기반하여 답변하라.:\n\n{context}",
        ),
        MessagesPlaceholder(variable_name="messages"),
    ]
)

document_chain = create_stuff_documents_chain(llm, question_answering_prompt) | StrOutputParser()

# query augmentation chain
query_augmentation_prompt = ChatPromptTemplate.from_messages(
    [
        MessagesPlaceholder(variable_name="messages"), # 기존 대화 내용
        (
            "system",
            "기존의 대화 내용을 활용하여 사용자의 아래 질문의 의도를 파악하여 명료한 한 문장의 질문으로 변환하라. 대명사나 이, 저, 그와 같은 표현을 명확한 명사로 표현하라. :\n\n{query}",
        ),
    ]
)

query_augmentation_chain = query_augmentation_prompt | llm | StrOutputParser()


from langchain_core.messages import HumanMessage

if __name__ == "__main__":
    # 1. 질문 입력 및 관련 문서 검색
    query = "서울 2040 도시기본계획의 주요 목표는 무엇인가?"    
    docs = retriever.invoke(query)
    print(f"검색된 문서 개수: {len(docs)}")

    answer = document_chain.invoke({
        "context": docs,
        "messages": [HumanMessage(content=query)]
    })
    print("[답변 결과]")
    print(answer)

# 답변 생성 모델인 DeepSeek는 로컬 환경에서 실행되지만, 임베딩 과정에서는 OpenAI API를 사용하고 있어 기업 내부 문서나 사용자 질의가 외부 서버로 전송될 수 있다. 따라서 완전한 폐쇄형 RAG 시스템을 구축하려면 임베딩 모델 역시 로컬 모델로 변경하고 벡터 DB를 재구축해야 한다.